from collections.abc import Sequence
from datetime import datetime, date
import json
from pandas import DataFrame
import operator
from sqlalchemy import (
    BOOLEAN, ColumnElement, Date, Select,
    and_, asc, cast, desc, func, literal_column, not_, or_, select, true
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import TIMESTAMP
from sqlalchemy.engine import CursorResult
from sqlalchemy.engine.row import Row
from sqlalchemy.orm import Query, Session
from sqlalchemy.sql.elements import BinaryExpression
from sqlalchemy.sql.selectable import TableValuedAlias, TableValuedColumn


from .config import get_environment, load_config, SCHEMA_MAP
from .db import (
    Base,
    get_engine, 
    session_maker
)
from .models import (
    BackcountryUnit,
    BackcountryUser,
    BRFC,
    BRFCCheckout,
    Itinerary, 
    PartyMember, 
    Permit, 
    TABLES
)


# Whitelist of operators that user-supplied filters may use
OPERATORS = {
    '=': operator.eq,
    '<>': operator.ne,
    '>': operator.gt,
    '<': operator.lt,
    '>=': operator.ge,
    '<=': operator.le,
    'in': lambda col, val: col.in_(val),
    'not in': lambda col, val: col.not_in(val),
    'like': lambda col, val: col.like(val),
    'between': lambda col, val: col.between(*val),
    'is': lambda col, val: col.is_(val),
    'is not': lambda col, val: col.is_not(val),
}

# Keyword-friendly lookup names used by PermitQuery.where()
LOOKUPS = {
    'eq': operator.eq,
    'ne': operator.ne,
    'gt': operator.gt,
    'lt': operator.lt,
    'gte': operator.ge,
    'lte': operator.le,
    'in': lambda col, val: col.in_(val),
    'not_in': lambda col, val: col.not_in(val),
    'like': lambda col, val: col.like(val),
    'ilike': lambda col, val: col.ilike(val),
    'between': lambda col, val: col.between(*val),
    # isnull=True -> IS NULL, isnull=False -> IS NOT NULL
    'isnull': lambda col, val: col.is_(None) if val else col.is_not(None),
}

# Symbolic spellings (e.g. from a UI) mapped to lookup names
ALIASES = {
    '=': 'eq', '<>': 'ne', '>': 'gt', '<': 'lt', '>=': 'gte', '<=': 'lte',
    'not in': 'not_in',
}

# Longest window the nightly functions will expand (guards user input)
MAX_NIGHTS = 366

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
    return ([dict(row) for row in result.mappings()])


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
        column_name: getattr(orm_class_instance, column_name)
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


def apply_filters(stmt: Select, filters: list[dict]) -> Select:
    """
    Filter a query by user-supplied specs, using only columns it exposes
    
    """
    # Wrapping in a subquery avoids WHERE-vs-HAVING problems on aggregates;
    # Postgres pushes simple predicates back down, so it's usually no slower
    sub = stmt.subquery()
    out = select(sub)
    for f in filters:
        col = sub.c.get(f['column'])      # only exposed columns can be filtered
        op = OPERATORS.get(f.get('operator', '=').lower())
        if col is None or op is None:
            raise ValueError(f'Invalid filter: {f}')
        out = out.where(op(col, f.get('comparand')))
    return out


def _slept_on(night: date | datetime) -> ColumnElement:
    """
    Itinerary covers `night` (the night that starts on that date).
    end_date is the departure day, so it is excluded.
    """
    return and_(Itinerary.start_date <= night, night < Itinerary.end_date)


def _validate_dates(
        start: date | str, 
        end: date | str,
        check_range: bool = False
    ) -> tuple[date, date]:
    """
    Check that a start and end date are both valid

    Args:
        start: start date
        end: end date
        check_range: boolean flag indicating whether to check that the 
            difference between start and end doesn't exceed `MAX_NIGHTS`. This 
            is important for any calls to `_night_series()` because a large 
            range could generate a query response that is too large

    Raises:
        ValueError: raised if 
            1) start or end is not truthy and and either a string 
            in the format YYYY-mm-dd or a `datetime.date`
            2) start is after end
            3) if `check_range` is True and the difference between start and end is greater than `MAX_NIGHTS`
    Returns:
        tuple of (start_date, end_date) as `datetime.date`s
    """
    
    if not start:
        raise ValueError('start date was empty or not specified')
    if not end:
        raise ValueError('end date was empty or not specified')
    if isinstance(start, str):
        try:
            start = date.strptime(start, '%Y-%m-%d')
        except ValueError:
            raise ValueError(
                f'invalid start date: "{start}".' 
                ' Format must be YYYY-mm-dd'
            )
    if isinstance(end, str):
        try:
            end = date.strptime(end, '%Y-%m-%d')
        except ValueError:
            raise ValueError(
                f'invalid end date: "{end}". Format must be YYYY-mm-dd'
            )
    if not isinstance(start, date):
        raise ValueError(
            'start date must be either datetime.date or str.' 
            f' Received {type(start)}'
        )
    if not isinstance(end, date):
        raise ValueError(
            'end date must be either datetime.date or str.' 
            f' Received {type(end)}'
        )
    
    if end < start:
        raise ValueError('end must not be before start')
    
    if check_range and (end - start).days + 1 > MAX_NIGHTS:
        raise ValueError(f'Window is limited to {MAX_NIGHTS} nights')
    
    return start, end


def _night_series(
        start: date | str, 
        end: date | str
    ) -> tuple[TableValuedAlias, TableValuedColumn]:
    """
    One row per night from `start` to `end` inclusive. Returns the
    aliased series (to join) and a DATE expression for each night.
    """

    start, end = _validate_dates(start, end, check_range=True)
    
    series = func.generate_series(
        # Plain timestamps (not timestamptz) avoid time-zone surprises
        cast(start, TIMESTAMP),
        cast(end, TIMESTAMP),
        literal_column("interval '1 day'"),
    ).alias('night')
    
    return series, cast(series.column, Date).label('night')


class PermitQuery:
    """
    Chainable permit query. Every method returns a NEW object, so a shared
    base query is never modified by later chaining.

    Joins to itineraries and BRFC checkouts are added on demand and only
    once, however many methods need them. Both are one-to-many from Permit,
    so using both can multiply rows; use distinct() or distinct_on() when
    you only want one row per permit.
    """

    # Allowlist for where(): field name -> (column, join it requires).
    # Only register columns that are safe for users to filter on.
    FIELDS = {
        'permit_number': (Permit.permit_number, None),
        'is_admin': (Permit.is_admin, None),
        'exclude': (Permit.exclude_from_quota, None),
        'is_bikepacking': (Permit.is_bikepacking, None),
        'is_packrafting': (Permit.is_packrafting, None),
        'is_mountaineering': (Permit.is_mountaineering, None),
        'party_size': (Permit.party_size, None),
        'unit': (Itinerary.backcountry_unit_number, 'itineraries'),
        'start_date': (Itinerary.start_date, 'itineraries'),
        'end_date': (Itinerary.end_date, 'itineraries'),
        'is_trip_leader': (PartyMember.is_trip_leader, 'itineraries'),
        'brfc_number': (BRFC.brfc_number, 'brfc_checkouts'),
        'checkout_date': (BRFCCheckout.checkout_date, 'brfc_checkouts'),
        'checkin_date': (BRFCCheckout.checkin_date, 'brfc_checkouts'),
        'first_name': (BackcountryUser.first_name, 'backcountry_users'),
        'last_name': (BackcountryUser.last_name, 'backcountry_users'),
    }

    def __init__(
            self,
            stmt: Select | None = None,
            joined: frozenset = frozenset(),
            sealed: bool = False,
            night_column: TableValuedColumn | None = None,
    ):
        # Default base selects only the permit number; add more explicitly
        self._stmt = stmt if stmt is not None else select(Permit.permit_number)
        self._joined = joined    # names of joins already applied
        self._sealed = sealed    # True once filter() wrapped the statement
        # Store a reference the series column created by _night_series(), so it 
        #   can be used in other query constructs like a GROUP BY clause
        self._night_column = night_column 

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _clone(
            self,
            stmt: Select,
            joined: frozenset | None = None,
            sealed: bool | None = None,
            night_column: ColumnElement | None = None,
    ) -> PermitQuery:
        """Copy the query, carrying over any state that isn't overridden.

        Args:
            stmt: Statement for the new instance.
            joined: Names of applied joins.
            sealed: Whether filter() has wrapped the statement.
            night_column: Date expression for each night.

        Returns:
            A new PermitQuery.
        """
        return PermitQuery(
            stmt,
            self._joined if joined is None else joined,
            self._sealed if sealed is None else sealed,
            # "is None" matters: SQL expressions can't be tested for truth
            self._night_column if night_column is None else night_column,
        )


    def _open(self) -> None:
        # After filter() the statement is a subquery; joins no longer apply
        if self._sealed:
            raise RuntimeError('Query is sealed by filter(); call it last.')


    def _with_itineraries(self) -> PermitQuery:
        self._open()
        if 'itineraries' in self._joined:
            return self
        stmt = (
            self._stmt
            # Outer joins keep permits that have no related rows
            .join(
                PartyMember,
                PartyMember.permit_number == Permit.permit_number,
                isouter=True,
            )
            .join(
                Itinerary,
                Itinerary.party_member_id == PartyMember.id,
                isouter=True,
            )
        )
        
        return self._clone(stmt, self._joined | {'itineraries'})


    def _with_brfc_checkouts(self) -> PermitQuery:
        self._open()
        if 'brfc_checkouts' in self._joined:
            return self
        stmt = (
            self._stmt
            .join(
                BRFCCheckout,
                BRFCCheckout.permit_number == Permit.permit_number,
                isouter=True,
            )
            .join(BRFC, BRFC.id == BRFCCheckout.brfc_id, isouter=True)
        )
        
        return self._clone(stmt, self._joined | {'brfc_checkouts'})


    def _with_backcountry_users(self) -> PermitQuery:
         self._open()
         if 'backcountry_users' in self._joined:
              return self
         self._with_itineraries()
         stmt = (
            self._stmt
            .join(
                BackcountryUser,
                BackcountryUser.id == PartyMember.backcountry_user_id,
                isouter=True,
            )
         )
         
         return self._clone(stmt, self._joined | {'backcountry_users'})

    # ------------------------------------------------------------------
    # Selecting columns
    # ------------------------------------------------------------------

    def select(self, *columns) -> PermitQuery:
        """Add arbitrary columns (they must belong to already-joined tables)."""
        self._open()
        return self._clone(self._stmt.add_columns(*columns))


    def select_itineraries(self) -> PermitQuery:
        """Add itinerary columns, joining itineraries if needed."""
        q = self._with_itineraries()
        return q._clone(q._stmt.add_columns(
            Itinerary.backcountry_unit_number,
            Itinerary.start_date,
            Itinerary.end_date,
        ))


    def select_brfc(self) -> PermitQuery:
        """Add BRFC checkout columns, joining checkouts if needed."""
        q = self._with_brfc_checkouts()
        return q._clone(q._stmt.add_columns(
            BRFC.brfc_number,
            BRFCCheckout.checkout_date,
            BRFCCheckout.checkin_date,
        ))


    def select_backcountry_user_name(self) -> PermitQuery:
        """
        Add first and last name from the backcountry_users table
        """
        q = self._with_backcountry_users()
        return q._clone(q._stmt.add_columns(
            BackcountryUser.first_name,
            BackcountryUser.last_name
        ))
    
    # ------------------------------------------------------------------
    # Itinerary filters
    # ------------------------------------------------------------------

    def between(self, start: date, end: date) -> PermitQuery:
        """Permits with an itinerary overlapping [start, end]."""

        _validate_dates(start, end, check_range=False)
        
        q = self._with_itineraries()
        # Overlap: starts before the range ends, ends after it starts
        return q._clone(q._stmt.where(
            Itinerary.start_date <= end,
            Itinerary.end_date >= start,
        ))


    def in_units(self, unit_numbers: Sequence[int]) -> PermitQuery:
        """Permits with an itinerary in any of the given backcountry units."""
        q = self._with_itineraries()
        return q._clone(q._stmt.where(
            Itinerary.backcountry_unit_number.in_(unit_numbers)
        ))

    @property
    def night_column(self) -> ColumnElement:
        """Date expression for each night, for use in GROUP BY.

        Raises:
            ValueError: If on_nights() hasn't been called.
        """
        if self._night_column is None:
            raise ValueError('Call on_nights() before using night_column')
        return self._night_column


    def on_nights(self, start: date, end: date) -> PermitQuery:
        """Expand to one row per itinerary per night slept.

        Args:
            start: First night to include.
            end: Last night to include.

        Returns:
            A new PermitQuery with a `night` column.

        Raises:
            ValueError: If already applied or the dates are invalid.
        """
        q = self._with_itineraries()
        if 'nights' in q._joined:
            raise ValueError('on_nights() can only be applied once')

        series, night = _night_series(start, end)
        stmt = (
            q._stmt
            # Inner join keeps only nights covered by an itinerary
            .join(series, _slept_on(night))
            # Label it so subqueries can refer to .c.night
            .add_columns(night.label('night'))
        )
        # Pass by keyword so it can't land in the `sealed` slot
        return q._clone(stmt, q._joined | {'nights'}, night_column=night)

    # ------------------------------------------------------------------
    # BRFC filters
    # ------------------------------------------------------------------

    def with_brfc(self, brfc_numbers: Sequence[str]) -> PermitQuery:
        """Permits that checked out any of the given BRFC numbers."""
        q = self._with_brfc_checkouts()
        
        return q._clone(q._stmt.where(BRFC.brfc_number.in_(brfc_numbers)))


    def checked_out_between(
            self, start: datetime, end: datetime
    ) -> PermitQuery:
        """Permits with a BRFC checkout overlapping [start, end]."""

        _validate_dates(start, end, check_range=False)
        
        q = self._with_brfc_checkouts()
        # A NULL checkin_date means the BRFC is still checked out
        return q._clone(q._stmt.where(
            BRFCCheckout.checkout_date <= end,
            or_(
                BRFCCheckout.checkin_date.is_(None),
                BRFCCheckout.checkin_date >= start,
            ),
        ))


    def currently_checked_out(self) -> PermitQuery:
        """Permits holding a BRFC that has not been checked in."""
        q = self._with_brfc_checkouts()
        
        return q._clone(q._stmt.where(BRFCCheckout.checkin_date.is_(None)))

    
    # ------------------------------------------------------------------
    # Compact filtering by field name
    # ------------------------------------------------------------------

    def _ensure_join(self, join_name: str | None) -> PermitQuery:
        # Map a FIELDS join label to the method that adds that join once
        if join_name == 'itineraries':
            return self._with_itineraries()
        if join_name == 'brfc_checkouts':
            return self._with_brfc_checkouts()
        if join_name == 'backcountry_users':
            return self._with_backcountry_users()
        
        return self


    def where(self, *specs, **lookups) -> PermitQuery:
        """
        Filter by field name; any join the field needs is added once.

        Keyword form is `field__lookup=value`. The lookup defaults to eq,
        or to `in` when the value is a list, tuple or set:

            q.where(unit__in=[3, 7], is_admin=False, start_date__gte=d1)

        Positional form takes (field, operator, value) triples, which suits
        JSON from a UI. Operators may be symbols or lookup names:

            q.where(['unit', 'in', [3, 7]], ['party_size', '>=', 4])

        Only fields listed in FIELDS are allowed. Conditions are ANDed.
        """
        self._open()
        triples = []
        for spec in specs:
            entry = self.FIELDS.get(spec[0])
            if entry is None:
                raise ValueError(f'Unknown field: {field!r}')
            field = entry[0]
            if len(spec) == 1 and isinstance(field.type, BOOLEAN):
                # boolean field with just field name
                triples.append((spec[0], '=', True))
            elif len(spec) == 3:
                # Normal field with field name, operator, value
                triples.append(tuple(spec))
            else:
                raise ValueError(f'Expected (field, operator, value): {spec}')
        
        for key, value in lookups.items():
            # 'unit__in' -> ('unit', 'in', value); 'unit' -> ('unit', '', v)
            field, _, lookup = key.partition('__')
            triples.append((field, lookup, value))

        q = self
        for field, lookup, value in triples:
            entry = self.FIELDS.get(field)
            if entry is None:
                raise ValueError(f'Unknown field: {field!r}')
            column, join_name = entry

            lookup = str(lookup or '').lower()
            lookup = ALIASES.get(lookup, lookup)
            if not lookup:
                # Collections mean "any of"; anything else means equals
                many = isinstance(value, (list, tuple, set, frozenset))
                lookup = 'in' if many else 'eq'
            apply_lookup = LOOKUPS.get(lookup)
            if apply_lookup is None:
                raise ValueError(f'Unknown lookup: {lookup!r}')

            q = q._ensure_join(join_name)
            q = q._clone(q._stmt.where(apply_lookup(column, value)))

        return q

    # ------------------------------------------------------------------
    # Distinct, ordering, user filters
    # ------------------------------------------------------------------

    def distinct(self) -> PermitQuery:
        """
        SELECT DISTINCT over the selected columns. Any ORDER BY column
        must also be selected (Postgres requirement).
        """
        self._open()
        
        return self._clone(self._stmt.distinct())


    def distinct_on(
            self, *columns, order_by: Sequence = ()
    ) -> PermitQuery:
        """
        Postgres DISTINCT ON: keep one row per distinct value of `columns`.
        `order_by` decides which row survives within each group, e.g.
        [BRFCCheckout.checkout_date.desc()] keeps the latest checkout.
        Replaces any earlier ordering. Not supported on SQLite.
        """
        self._open()
        stmt = (
            self._stmt
            .distinct(*columns)
            # DISTINCT ON columns must lead the ORDER BY
            .order_by(None)
            .order_by(*columns, *order_by)
        )
        
        return self._clone(stmt)


    def order_by(self, *columns) -> PermitQuery:
        """Append ORDER BY columns."""
        self._open()
        
        return self._clone(self._stmt.order_by(*columns))


    def filter(self, specs: list[dict]) -> PermitQuery:
        """
        Apply user-supplied filters (see apply_filters). This wraps the
        statement in a subquery, so call it after every other method.
        """
        self._open()
        
        return self._clone(apply_filters(self._stmt, specs), sealed=True)

    # ------------------------------------------------------------------
    # Output
    # ------------------------------------------------------------------

    @property
    def stmt(self) -> Select:
        """Plain Select escape hatch. Treat as one-way: don't re-chain."""
        return self._stmt


    def sql(self, session) -> str:
        """
        Thin wrapper to get compiled SQL from the stmt

        Args:
            session (_type_): SqlAlchemy session

        Returns:
            str: SQL string
        """
        return get_sql(self.stmt, session)
    
    
    def all(self, session: Session, limit: int | None = 1000) -> list[dict]:
        """Execute and return rows as dicts; pass limit=None for no cap."""
        stmt = self._stmt if limit is None else self._stmt.limit(limit)
        result = session.execute(stmt)
        
        return [dict(row) for row in result.mappings()]


    def count(self, session: Session) -> int:
        """
        Count the rows this query returns. Call distinct() or distinct_on()
        first to count unique permits rather than joined rows.
        """
        # Ordering is irrelevant to a count, so drop it
        sub = self._stmt.order_by(None).subquery()
        
        return session.scalar(select(func.count()).select_from(sub))


def get_sql(stmt: Select, session: Session) -> str:
    """
    Get the compiled underlying SQL from a Select statement 
    (mostly for debugging).

    Returns:
        The SQL with schema names and parameter values inlined.
    """
    # Passing the statement helps pick the right bind if there are several
    bind = session.get_bind(clause=stmt)
    schema_map = bind.get_execution_options().get('schema_translate_map')

    compiled = stmt.compile(
        # Needed to render Postgres features such as DISTINCT ON
        dialect=postgresql.dialect(),
        schema_translate_map=schema_map,
        # Only substitute schema names if there is a map to apply
        render_schema_translate=schema_map is not None,
        compile_kwargs={'literal_binds': True},
    )

    # compile() returns a Compiled object, so convert it to a string
    return str(compiled)


def nightly_occupancy(
          start: date | str, 
          end: date | str, 
          unit_numbers: list[int] = None,
          use_excluded_permits: bool = False
    ) -> Select:

    series, night = _night_series(start, end)
    stmt = (
        select(
            night,
            BackcountryUnit.unit_number.label('unit_number'),
            BackcountryUnit.unit_name.label('unit_name'),
            BackcountryUnit.quota,
            func.count(Itinerary.id).label('occupancy'),
            func.count(PartyMember.permit_number.distinct()).label('parties'),
        )
        .select_from(BackcountryUnit)
        .join(series, true())          # every unit x every night
        .join(
            Itinerary, 
            and_(
                Itinerary.backcountry_unit_number == 
                    BackcountryUnit.unit_number,
                _slept_on(night),
            ), 
            isouter=True
        )
        .join(
            PartyMember, 
            PartyMember.id == Itinerary.party_member_id,
            isouter=True
        )
        .group_by(
            night, 
            BackcountryUnit.unit_number,
            BackcountryUnit.unit_name, 
            BackcountryUnit.quota
        )
        .order_by(night, BackcountryUnit.unit_number)
    )
    
    if unit_numbers:
        # Narrow before the cross join so fewer rows are generated
        stmt = stmt.where(BackcountryUnit.unit_number.in_(unit_numbers))

    if not use_excluded_permits:
        stmt.join(
            Permit,
            PartyMember.permit_number == Permit.permit_number
        ).where(not_(Permit.exclude_from_quota))
    
    return stmt


def nightly_party_sizes(
        start: date | str,
        end: date | str,
        unit_numbers: list[int] | None = None,
        use_excluded_permits: bool = False
    ) -> Select:
    """Count each party's members per unit per night.

    Args:
        start: First night to include.
        end: Last night to include.
        unit_numbers: Units to include. All units if omitted.

    Returns:
        Select with permit_number, night, unit_number and party_size.
    """
    q = PermitQuery().on_nights(start, end)
    if unit_numbers:
        q = q.in_units(unit_numbers)
    if not use_excluded_permits:
        q = q.where(exclude=False)

    q = q.select(
        Itinerary.backcountry_unit_number.label('unit_number'),
        # Distinct guards against duplicate itinerary rows
        func.count(PartyMember.id.distinct()).label('party_size'),
    )
    # permit_number is already selected by the base query
    return q.stmt.group_by(
        Permit.permit_number,
        q.night_column,
        Itinerary.backcountry_unit_number,
    )


def occupancy_with_parties(
        start: date | str,
        end: date | str,
        unit_numbers: list[int] | None = None,
        use_excluded_permits: bool = False
    ) -> Select:
    """Join nightly unit occupancy to the parties making it up.

    Args:
        start: First night to include.
        end: Last night to include.
        unit_numbers: Units to include. All units if omitted.

    Returns:
        Select with one row per unit, night and party.
    """
    # Ordering is applied to the outer query instead
    occupancy = (
        nightly_occupancy(start, end, unit_numbers, use_excluded_permits)
        .order_by(None)
        .subquery('occupancy')
    )
    parties = (
        nightly_party_sizes(start, end, unit_numbers)
        .subquery('party_nights')
    )

    return (
        select(occupancy, parties.c.permit_number, parties.c.party_size)
        # Outer join keeps unit-nights with nobody in them
        .outerjoin(
            parties,
            and_(
                parties.c.night == occupancy.c.night,
                parties.c.unit_number == occupancy.c.unit_number,
            ),
        )
        .order_by(
            occupancy.c.night,
            occupancy.c.unit_number,
            parties.c.permit_number,
        )
    )

# def trip_leader(
#         stmt: Select | None = None
#     ) -> Select:

#     return (stmt or PermitQuery().stmt).join(
#         PermitQuery().where(['is_trip_leader']).select_backcountry_user_name()
#     )
