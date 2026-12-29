"""Pipeline state in Postgres (``pipeline_state`` table) for the cloud daily job.

- ``staged``: the three staged parquet tables, packed as a tar.gz, plus the staged injury report
  snapshots (``injury_reports.parquet`` and ``injury_snapshots.parquet``) once they exist
- ``champion``: the champion ``GameModel`` (joblib) plus its provenance in ``meta``
- ``player_champion``: the champion ``PlayerModel`` (joblib) plus its provenance
- ``score_champion``: the projected-score champion ``ScorePair`` (joblib) plus its provenance
- ``live_champion``: the live win-probability champion ``LiveModel`` (joblib) plus its provenance

GitHub Actions can't reach stats.nba.com and has no MLflow store, so it pulls these, adds new games
from cdn.nba.com box scores, predicts, publishes, and pushes ``staged`` back.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import tarfile
from pathlib import Path
from typing import Any

import joblib
from sqlalchemy import Engine, func, select

from tipoff.config import STAGED_DIR
from tipoff.db import tables, upsert

STAGED_FILES = ("games.parquet", "team_games.parquet", "player_games.parquet")
# Packed when present; an archive from before they existed is still accepted.
OPTIONAL_FILES = ("injury_reports.parquet", "injury_snapshots.parquet")

# A folder the workflows keep between runs with actions/cache, so unchanged state isn't downloaded.
CACHE_ENV = "TIPOFF_STATE_CACHE"


class StateError(RuntimeError):
    pass


def push(engine: Engine, key: str, data: bytes, meta: dict[str, Any] | None = None) -> str:
    digest = hashlib.sha256(data).hexdigest()
    _remember(key, digest, data)
    row = {"key": key, "data": data, "sha256": digest, "bytes": len(data),
           "meta": meta or {}, "updated_at": func.now()}  # fmt: skip
    upsert(engine, tables(engine)["pipeline_state"], [row], ["key"],
           update=["data", "sha256", "bytes", "meta", "updated_at"])  # fmt: skip
    return digest


def _cache_file(key: str, digest: str) -> Path | None:
    root = os.environ.get(CACHE_ENV)
    return Path(root) / f"{key}-{digest}.bin" if root else None


def _remember(key: str, digest: str, data: bytes) -> None:
    """Keep the bytes on disk for the next run (only where ``CACHE_ENV`` is set), one per key."""
    path = _cache_file(key, digest)
    if path is None or path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    for old in path.parent.glob(f"{key}-{'[0-9a-f]' * 64}.bin"):
        old.unlink()
    path.write_bytes(data)


def _recall(key: str, digest: str) -> bytes | None:
    path = _cache_file(key, digest)
    data = path.read_bytes() if path is not None and path.exists() else None
    # Trusted only if it's exactly what the database says it should be.
    return data if data is not None and hashlib.sha256(data).hexdigest() == digest else None


def pull(engine: Engine, key: str) -> tuple[bytes, dict[str, Any]]:
    """The stored bytes and their meta. The database is asked for the checksum first, and for the
    bytes only when the copy on disk (see ``CACHE_ENV``) isn't the same: Neon's free plan has 5 GB
    of transfer a month. They come in binary, because text (the default) doubles their size."""
    t = tables(engine)["pipeline_state"]
    for _ in range(2):  # once more if another job replaced it between the two reads
        with engine.connect() as conn:
            row = conn.execute(select(t.c.sha256, t.c.meta).where(t.c.key == key)).first()
            if row is None:
                raise StateError(
                    f"No '{key}' in pipeline_state. Run `tipoff state push` locally first."
                )
            data = _recall(key, row.sha256)
            if data is None:
                with conn.connection.cursor(binary=True) as cur:
                    cur.execute("select data from pipeline_state where key = %s", (key,))
                    data = bytes(cur.fetchone()[0])
        if hashlib.sha256(data).hexdigest() == row.sha256:
            _remember(key, row.sha256, data)
            return data, dict(row.meta or {})
    raise StateError(f"Checksum mismatch for '{key}'")


def pack_staged(staged_dir: Path = STAGED_DIR) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name in STAGED_FILES:
            tar.add(staged_dir / name, arcname=name)
        for name in OPTIONAL_FILES:
            if (staged_dir / name).exists():
                tar.add(staged_dir / name, arcname=name)
    return buf.getvalue()


def unpack_staged(data: bytes, staged_dir: Path = STAGED_DIR) -> None:
    staged_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        members = {m.name: m for m in tar.getmembers()}
        names = set(members)
        if (not set(STAGED_FILES) <= names <= {*STAGED_FILES, *OPTIONAL_FILES}
                or not all(m.isfile() for m in members.values())):  # fmt: skip
            raise StateError(f"Unexpected staged archive contents: {sorted(members)}")
        for name in (*STAGED_FILES, *OPTIONAL_FILES):  # only expected plain files, never paths
            if name in members:
                (staged_dir / name).write_bytes(tar.extractfile(members[name]).read())


def push_staged(engine: Engine, staged_dir: Path = STAGED_DIR) -> str:
    import pandas as pd

    games = pd.read_parquet(staged_dir / "games.parquet", columns=["game_date"])
    meta = {"rows": len(games), "through": str(games["game_date"].max().date())}
    return push(engine, "staged", pack_staged(staged_dir), meta)


def push_injuries(engine: Engine, staged_dir: Path = STAGED_DIR) -> dict[str, Any]:
    """Put the local injury report tables into the stored ``staged`` archive, keeping its game
    history as it is (the cloud's may be newer than the local one)."""
    import shutil
    import tempfile

    data, meta = pull(engine, "staged")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        unpack_staged(data, work)
        for name in OPTIONAL_FILES:
            shutil.copyfile(staged_dir / name, work / name)
        push(engine, "staged", pack_staged(work), meta)
    return meta


def pull_staged(engine: Engine, staged_dir: Path = STAGED_DIR) -> dict[str, Any]:
    data, meta = pull(engine, "staged")
    unpack_staged(data, staged_dir)
    return meta


def pull_player_games(engine: Engine) -> Any:
    """The box scores in the stored ``staged`` history, read in memory (nothing is written to
    disk: the game-night job only needs today's player ratings)."""
    import pandas as pd

    data, _ = pull(engine, "staged")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        return pd.read_parquet(io.BytesIO(tar.extractfile("player_games.parquet").read()))


def push_champion(engine: Engine, model: Any, info: dict[str, Any]) -> str:
    buf = io.BytesIO()
    joblib.dump(model, buf)
    meta = json.loads(json.dumps(info, default=str))
    return push(engine, "champion", buf.getvalue(), meta)


def pull_champion(engine: Engine) -> tuple[Any, dict[str, Any]]:
    """The champion GameModel and its provenance (model_version, run_id, trained_at, ...).

    The bytes come only from our own database, written by `tipoff state push`."""
    data, meta = pull(engine, "champion")
    return joblib.load(io.BytesIO(data)), meta


def push_player_champion(engine: Engine, model: Any, info: dict[str, Any]) -> str:
    buf = io.BytesIO()
    joblib.dump(model, buf)
    meta = json.loads(json.dumps(info, default=str))
    return push(engine, "player_champion", buf.getvalue(), meta)


def pull_player_champion(engine: Engine) -> tuple[Any, dict[str, Any]]:
    """The champion PlayerModel and its provenance; bytes only from our own database."""
    data, meta = pull(engine, "player_champion")
    return joblib.load(io.BytesIO(data)), meta


def push_score_champion(engine: Engine, model: Any, info: dict[str, Any]) -> str:
    buf = io.BytesIO()
    joblib.dump(model, buf)
    meta = json.loads(json.dumps(info, default=str))
    return push(engine, "score_champion", buf.getvalue(), meta)


def pull_score_champion(engine: Engine) -> tuple[Any, dict[str, Any]]:
    """The projected-score champion ScorePair and its provenance; bytes only from our own
    database."""
    data, meta = pull(engine, "score_champion")
    return joblib.load(io.BytesIO(data)), meta


def push_live_champion(engine: Engine, model: Any, info: dict[str, Any]) -> str:
    buf = io.BytesIO()
    joblib.dump(model, buf)
    meta = json.loads(json.dumps(info, default=str))
    return push(engine, "live_champion", buf.getvalue(), meta)


def push_live_player_champion(engine: Engine, model: Any, info: dict[str, Any]) -> str:
    buf = io.BytesIO()
    joblib.dump(model, buf)
    meta = json.loads(json.dumps(info, default=str))
    return push(engine, "live_player_champion", buf.getvalue(), meta)


def pull_live_player_champion(engine: Engine) -> tuple[Any, dict[str, Any]] | None:
    """The live player-line champion (Phase 22), or None when none has been pushed: the
    game-night job then writes the win probability only."""
    try:
        data, meta = pull(engine, "live_player_champion")
    except StateError:
        return None
    return joblib.load(io.BytesIO(data)), meta


def pull_live_champion(engine: Engine) -> tuple[Any, dict[str, Any]]:
    """The live win-probability champion and its provenance; bytes only from our own database."""
    data, meta = pull(engine, "live_champion")
    return joblib.load(io.BytesIO(data)), meta
