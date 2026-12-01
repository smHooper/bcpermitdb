import datetime
from pandas import DataFrame
from sqlalchemy import (
    create_engine,
    Column,
    INTEGER,
    MetaData,
    TIMESTAMP,
    VARCHAR
)
from sqlalchemy.engine import Engine, CursorResult
from sqlalchemy.orm import (
    DeclarativeBase,
    sessionmaker,
    Query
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


def sanitize_query_value(value: Base) -> Base:
    """
    Python datetime.date* types are converted to strings in the JSON response 
    with a GMT timezone. When converting to a Javascript Date, this pushes the 
    local time back 8/9 hours (depending on Daylight Savings). To prevent this,
    just convert all datetime.date* types to string. Then when the Javascript
    Date() constructor is called, it assumes local time and converts 
    appropriately
    
    Args:
        value: The value returned for a single column in a SQLAlchemy Query 
            result

    Returns: 
        value of any type (except datetime/date)
    """
    if isinstance(value, (datetime.date, datetime.datetime)):
        value = value.strftime('%Y-%m-%d %H:%M')

    return value


def select_result_to_dict(
        result: CursorResult
    ) -> list[dict]:
    """
    Helper function to process from a session.execute() call

    Args:
        result: result of session.execute()
    
    Returns:
        list of dictionaries, where each dict represents a row
    """
    return ([ 
        {
            column_name: sanitize_query_value(value)
            for column_name, value in row._asdict().items()
        } 
        for row in result.all()
    ])


def orm_to_dict(
        orm_class_instance: Base, 
        selected_columns:list[str]=[], 
        prohibited_columns: dict={}
    ) -> dict:	
    """
    Helper function to process an ORM class instance into a dictionary

    Args:
        orm_class_instance: the SQLAlchemy ORM query result
        selected_columns: list of columns to return. Defaults to [].
        prohibited_columns: list of columns to exclude. Defaults to {}.

    Returns:
        _description_
    """
    exclude_columns = prohibited_columns.get(orm_class_instance.__table__.name) or []
    
    # If specific columns weren't specified, return all
    columns = (
        selected_columns or 
        [column.name for column in orm_class_instance.__table__.columns]
    )

    return {
        column_name: sanitize_query_value(getattr(orm_class_instance, column_name))
        for column_name in columns
        if column_name not in exclude_columns
    }


def select_result_to_dataframe(result: CursorResult) -> DataFrame:

    records = select_result_to_dict(result)

    if len(records) == 0:
        return DataFrame(columns=result.mappings().keys())
    else:
        return DataFrame(records)
    

def orm_to_dataframe(
        query_result: Query,
        selected_columns: list[str] | None = None,
        prohibited_columns: dict | None = None,
    ) -> DataFrame:

    selected_columns = selected_columns or []
    prohibited_columns = prohibited_columns or {}

    records = [
        orm_to_dict(row, selected_columns, prohibited_columns)
        for row in query_result
    ]
    if records:
        return DataFrame(records)

    # Empty result: derive columns from the query itself
    if isinstance(query_result, Query):
        columns = list(query_result.statement.selected_columns.keys())
        if selected_columns:
            columns = [c for c in columns if c in selected_columns]
        columns = [c for c in columns if c not in prohibited_columns]
        
        return DataFrame(columns=columns)

    return DataFrame()