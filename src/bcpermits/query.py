import datetime
import json
from pandas import DataFrame
from sqlalchemy import (
    asc,
    desc,
    select,
    text,
)
from sqlalchemy.engine import CursorResult
from sqlalchemy.engine.row import Row
from sqlalchemy.orm import Query
from sqlalchemy.sql.elements import BinaryExpression

from bcpermits.db import (
    Base,
    session_maker
)

from bcpermits.config import get_environment, load_config, SCHEMA_MAP
from bcpermits.db import (
    Base,
    get_engine, 
    session_maker
)
from bcpermits.models import TABLES


def get_where_clause(
		table_dict: dict, 
		table_name: str, 
		column_name: str, 
		operator: str='', 
		comparand: str | list | None=None
	) -> BinaryExpression:
	"""
	Helper to get a WHERE clause represented as a 
    sqlalchemy.sql.elements.BinaryExpression instance to be used in an ORM 
    query 

	Args:
	    table_dict: dictionary of table_name: ORM class as defined by 
            models.TABLES
	    table_name: name of the table for this clause
        column_name: name of the column for this clause
	    operator: SQL operator. This must be one of the keys in the 
            SQLA_OPERATORS dict or an empty string. If it's empty, column_name 
            must refer to a boolean field.
	    comparand: The value to compare the column's values to. If the operator
            is 'IN' or 'BETWEEN', comparand needs to be a list (for BETWEEN, 
            the list needs to be of length 2)

	Returns: WHERE clause as a BinaryExpression
	"""

	SQLA_OPERATORS = {
		'=':  '__eq__',
		'<>': '__ne__',
		'>':  '__gt__',
		'<':  '__lt__',
		'>=': '__ge__',
		'<=': '__le__',
		'in': 		'in_',
		'not in':   'not_in',
		'is': 		'is_',
		'is not': 	'is_not', 
		'like': 	'like',
		'not like': 'not_like',
		'between': 	'between'
	}

	if not table_name in table_dict:
		raise ValueError(f'There is no table with name "{table_name}" in the database')
	else:
		table = table_dict[table_name]

	if not hasattr(table, column_name):
		raise ValueError(f'The table "{table_name}" does not have the column "{column_name}"')
	else:
		column = getattr(table, column_name)

	if operator:
		operator = operator.lower()
		if not operator in SQLA_OPERATORS:
			raise ValueError(f'SQL operator not recognized: "{operator}"')
		
		sqla_operator_name = SQLA_OPERATORS[operator]
		if not hasattr(column, sqla_operator_name):
			raise ValueError(f'There is no matching operator "{operator}" for column "{column_name}"')

		if str(comparand).lower() == 'null':
			comparand = None

		sqla_operator = getattr(column, sqla_operator_name)
		
		# If the operator is BETWEEN, then
		expression = (
			sqla_operator(*comparand)
			if sqla_operator_name == 'between'
			else sqla_operator(comparand)
		)
	else:
		expression = column

	return expression


def query_db(query_params:dict):
    """
    Query the DB either using parameterized SQL statement or an ORM query

    Args:
        query_params: _description_

    Raises:
        RuntimeError: _description_

    Returns:
        _description_
    """
    sql = query_params.get('sql')
    where_clauses = query_params.get('where') or {}
    selects = query_params.get('select') or {}
    table_names = (
        query_params.get('tables') or 
        set([*where_clauses.keys(), *selects.keys()])
    )

    environment = get_environment(__file__)
    schema = SCHEMA_MAP[environment]
    app_config = load_config(environment)

    prohibited_columns = app_config.get('PHOHIBITED_QUERY_COLUMNS') or {}

    read_engine = get_engine(app_config, access='read', schema=schema)
    ReadSession = session_maker(read_engine)

    # If raw SQL was passed, execute it
    with ReadSession() as session:
        if sql:
            # List parameters have to be tuples
            params = {
                name: tuple(param) if isinstance(param, list) 
                else param 
                for name, param in (query_params.get('params') or {}).items()
            }
            result = session.execute(sql.replace('{schema}', schema), params)
            
            response_data = select_result_to_dict(result)

        # Otherwise, use the SQLAlchemy ORM
        elif len(table_names):
            
            result = (session
                .query(*[TABLES[table_name_] for table_name_ in table_names])
                .where(*[
                    get_where_clause(
                        TABLES,
                        table_name,
                        where.get('column_name'), 
                        where.get('operator') or '', 
                        where.get('comparand')
                    )
                    for table_name, table_wheres in where_clauses.items() 
                    for where in table_wheres
                    if where.get('column_name')
                ])
            )

            joins = query_params.get('joins')
            if joins:
                for join_ in joins: 
                    left_table = TABLES[join_.get('left_table')]
                    right_table = TABLES[join_.get('right_table')]
                    left_table_column = getattr(
                        left_table, 
                        join_.get('left_table_column')
                    )
                    right_table_column = getattr(
                        right_table, 
                        join_.get('right_table_column')
                    )
                    result = result.join(
                        right_table, 
                        left_table_column == right_table_column, 
                        isouter=join_.get('is_left'),
                        full=join_.get('is_full')
                    )

            order_by_clauses = query_params.get('order_by')
            if order_by_clauses:
                # If there are multiple ORDER BY columns, successive calls to 
                #	.order_by will modify the result accordingly
                for order_by in order_by_clauses:
                    table = TABLES[order_by['table_name']]
                    order = asc # function from sqla
                    if 'order' in order_by:
                        order = (
                            asc if order_by['order']
                                .lower().startswith('asc') 
                            else desc
                        )
                    result = result.order_by(
                        order(
                            getattr(table, order_by['column_name'])
                        )
                    )


            response_data = []
            if result.count():
                for row in result:
                    row_data = {}
                    # If there was more than one table passed to query(), the 
                    #	result will be a sqla.engine.row.Row, with separate 
                    #	class instances for each table. In that case, iterate
                    #	through each of them and combine
                    if isinstance(row, Row): 
                        for orm_instance in row:
                            selected_columns = selects.get(
                                    orm_instance.__table__.name
                                ) or []
                            row_data = {
                                **row_data, 
                                **orm_to_dict(
                                    orm_instance, 
                                    selected_columns=selected_columns,
                                    prohibited_columns=prohibited_columns
                                )
                            }
                    else:
                        row_data = orm_to_dict(row)
                    # Add to the list of dicts, which will 
                    response_data.append(row_data)
        else:
            raise RuntimeError(
                'Either "sql", "tables", or "where" given in reequest data. Request data:\n' + 
                json.dumps(query_params, indent=4)
            )
        
        return response_data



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