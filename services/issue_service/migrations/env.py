from aasha_common.db import Base
from aasha_common.migrations import run_env
from app import models  # noqa: F401 - registers this service's tables on Base.metadata

run_env(Base.metadata, version_table="alembic_version_issue")
