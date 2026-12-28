
from sqlalchemy import (
    Column,
    create_engine,
    INTEGER,
    MetaData,
    TIMESTAMP,
    VARCHAR
)
from sqlalchemy.engine import Engine, CursorResult
from sqlalchemy.engine.row import Row
from sqlalchemy.orm import (
    DeclarativeBase,
    sessionmaker
)


from .config import db_url

class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(column_0_label)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    })

class CodeMixin:
    id = Column(INTEGER, primary_key=True)
    code = Column(INTEGER, nullable=False, unique=True)
    name = Column(VARCHAR(50))
    sort_order = Column(INTEGER)

class MetadataMixin:
    entered_by = Column(VARCHAR(50))
    entry_time = Column(TIMESTAMP)
    modified_by = Column(VARCHAR(50))
    modified_time = Column(TIMESTAMP)


def get_engine(
        config, 
        access: str = 'read', 
        schema: str = 'public',
        engine_kwargs: dict = None) -> Engine:
    """
    Helper method to get a sqlalchemy engine with defaults

    Args:
        config: Configuration dictionary containing database connection 
            parameters
        access : Database access level
        schema : Database schema to use

    Returns:
        A sqlalchemy Engine
    """
    kwargs = {
        'pool_pre_ping': True,
        'connect_args': {'options': f'-csearch_path={schema}'},
        **(engine_kwargs or {})
    }
    return (
        create_engine(
            db_url(config, access=access.upper()), 
            **kwargs   
        )
        # Add schema explicitly to Select statements
        .execution_options(schema_translate_map={None: schema})
    )


def session_maker(
        engine: Engine | None = None,
        config: dict | None = None,
        access: str = 'read',
        schema: str = 'public'
    ) -> sessionmaker:
    """
    `sessionmaker` factory. If `engine` is not given, then `config`, `access`,
    and `schema` must all be specified to create an engine.

    Args:
        engine: SQLAlchemy engine
        config: config dictionary with DB_PARAMS property
        access: Database access level. Defaults to 'read'.
        schema: Database schema to use. Defaults to 'public'.

    Raises:
        ValueError: If either `engine`

    Returns:
        SQLAlachemy `sessionmaker`
    """

    if engine is not None:
        return sessionmaker(engine)
    elif config and access and schema:
        engine = get_engine(config, access=access, schema=schema)
        return sessionmaker(engine)
    else:
        raise ValueError(
            'You must specify either engine or config, access, and schema'
        )


def grant_permissions(
        connection, 
        schema: str, 
        read_role: str, 
        write_role: str
    ) -> None:
    """
    Grant the read/write roles access to everything currently in `schema`.

    Args:
        connection: _description_
        schema: _description_
        read_role: _description_
        write_role: _description_
    """

    # Quote identifiers safely instead of formatting raw strings into SQL
    q = connection.dialect.identifier_preparer.quote
    s, r, w = q(schema), q(read_role), q(write_role)

    statements = [
        f'GRANT USAGE ON SCHEMA {s} TO {r}, {w}',
        # read role: query-only (ALL TABLES includes views)
        f'GRANT SELECT ON ALL TABLES IN SCHEMA {s} TO {r}',
        f'GRANT SELECT ON ALL SEQUENCES IN SCHEMA {s} TO {r}',
        # write role: full DML (and sequence use for inserts)
        f'GRANT ALL ON ALL TABLES IN SCHEMA {s} TO {w}',
        f'GRANT ALL ON ALL SEQUENCES IN SCHEMA {s} TO {w}',
    ]
    for stmt in statements:
        connection.exec_driver_sql(stmt)