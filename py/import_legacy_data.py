"""
Migrate legacy data from old Access databases to the new PostgreSQL database.

Usage:
    python import_legacy_data.py path/to/legacy/data/dir
"""

from argparse import ArgumentParser
import hashlib
from pathlib import Path
from os import remove, PathLike
from pandas import (
    DataFrame, 
    Series,
    read_sql, 
    concat,
    isna,
    NA
)
from sqlalchemy import (
    select, 
    insert, 
    func,
    text
)
from sqlalchemy.orm import Session
import pyodbc
import re
import shutil
import sys
import tempfile
import warnings

from bcpermits.config import get_environment, load_config, SCHEMA_MAP
from bcpermits.db import (
    Base,
    get_engine, 
    session_maker,
    orm_to_dataframe,
    select_result_to_dataframe
)
from bcpermits.models import TABLES, LegacyImport

ACCESS_SEARCH_PATTERN = 'BC Permits Data *.mdb'

HASH_COLUMNS = [
    'Permit Number', 
    'year', 
    'from_admin', 
    'First Name',
    'Last Name',
    'Address']

# Common fields for joining permits/party_members/itineraries
PERMIT_JOIN_FIELDS = ['Permit Number', 'year', 'from_admin']

BC_USER_COLUMNS = {
    'Last Name':    'last_name',
    'First Name':   'first_name',
    'Address':      'address_1',
    'City':         'city',
    'State':        'state_code',
    'Zip':          'postal_code',
    'Country':      'country_code',
    'DLState':      'drivers_license_state_code',
    'DLNumber':     'drivers_license_number',
    'PPCountry':    'passport_country_code',
    'PPNumber':     'passport_number',
    'EmailAddress': 'email',
    'Phone':        'phone_number'
}

PERMIT_COLUMNS = {
    'Permit Number':        'legacy_permit_number',
    'Vehicle State':        'license_plate_state_code',
    'Vehicle License Number':'license_plate',
    'Tent Desc':            'tent_colors',
    'Comments - printed':   'comments_printed',
    'Comments - not printed':'comments_not_printed',
    #'InitialsRtn':          'checked_in_by' # make sure this is transferred to party_members
    'AdminPermit':          'is_admin',
    'IsBikepacking':        'is_bikepacking',
    'OwnBRFC':              'has_own_brfc',
    'Initials':             'issued_by',
    'Flagged':              'is_flagged'
}

BRFC_COLUMNS = {
    'BRFC#':    'brfc_number',
    'Comments': 'comments'
}

BRFC_CHECKOUT_COLUMNS = {
    'BRFC Number':      'legacy_brfc_number',
    'Date Out':         'checkout_date',
    'Date In':          'checkin_date'
}

PARTY_MEMBER_COLUMNS = {
    'Return Date': 'return_date'
}

ITINERARY_COLUMNS = {
    'Start Date':   'start_date',
    'End Date':     'end_date',
    'Unit Number':  'backcountry_unit_number'  
}

STATES = {
    'QU': 'QC',
    'NW': 'NT',
    'SA': 'SK'
}

COUNTRIES = {
    'Czech Rep':        'Czech Republic',
    'Columbia':         'Colombia', 
    'Gremany':          'Germany',
    'Holland':          'Netherlands', 
    'Korea':            'Korea, Republic of', 
    'Lituania':         'Lithuania', 
    'Saudia Arabia':    'Saudi Arabia',
    'Slovakia Republic':'Slovakia', 
    'US':               'United States', 
    'USA':              'United States', 
    'Usa':              'United States', 
    'usa':              'United States',
    'Visa-USA':         'United States'
}

def get_access_data(db_path:str | PathLike) -> dict[str, DataFrame]:
    '''
    Query all data from all tables in an access database
    
    Args:
        db_path: path to the original DB
    
    Returns:
        dict of {table_name: pandas DataFrame}
    '''
    # Copy to temp dir
    temp_dir = tempfile.gettempdir()
    shutil.copy(db_path, temp_dir)

    # Connect and run query
    temp_path = Path(temp_dir) / Path(db_path).name
    conn = pyodbc.connect(
        r'DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};DBQ=%s' % (temp_path)
    )

    # Get table names
    cursor = conn.cursor()
    table_names = [r.table_name for r in cursor.tables()]
    
    # Get data for each table
    with warnings.catch_warnings():
        # suppress pandas warnings about pyodbc connection
        warnings.simplefilter('ignore')
        data = {
            name: read_sql(f'SELECT * FROM [{name}]', conn)
            for name in table_names
            if not name.startswith('MSys')
        } 
    conn.close()

    # Try to delete the temp file
    try:
        remove(temp_path)
    except:
        # If it fails, it doesn't really matter
        pass

    return data


def load_access_data(mdb_files: list[str | PathLike]) -> dict[str, DataFrame]:
    """
    Read Access .mdb files and combine all years' data into a single DataFrame 
    for each table.

    Args:
        mdb_files: List of paths to Access .mdb files

    Returns:
        Dictionary mapping table names to combined DataFrames
    """
    data = {}
    
    for mdb in mdb_files:
        # Find the year in the filename
        match = re.search(r'\d{4}$', mdb.stem)
        if not match:
            mdb_files.remove(mdb) # drop so it's not archived
            continue # no year at the end, so ignore it
        year = int(match.group())

        for table_name, table_data in get_access_data(mdb).items():
            # Mark the table with the current year
            table_data['year'] = year

            # If this is from an admin permit file, the permit numbers will 
            #   conflict for the given year when combined. Mark whether or not 
            #   it is so files can be joined on that column too
            table_data['from_admin'] = ' admin ' in mdb.stem.lower()

            # Combine with all other years' data  
            data[table_name] = concat(
                [data.get(table_name, DataFrame()), table_data],
                ignore_index=True
            )

    return data


def row_hash(row: Series) -> str:
    """
    Create a sha256 hash for a Series

    Args:
        row: pandas Series representing a row of data

    Returns:
        str: The sha256 hash of the row
    """
    parts = []
    for v in row[HASH_COLUMNS]:
        if isna(v):
            # nulls hash as empty
            parts.append('')           
        elif isinstance(v, float) and v.is_integer():
            # 5.0 -> '5', so dtype changes don't alter hashes
            parts.append(str(int(v)))  
        else:
            parts.append(str(v).strip())

    return hashlib.sha256('\x1f'.join(parts).encode()).hexdigest()


def replace_code(data: Series, codes: Series | dict) -> Series:
    """
    Replace string values with numeric codes in a Series

    Args:
        data: pandas Series of string values to replace
        codes: pandas Series or dictionary mapping string values to numeric 
            codes

    Raises:
        ValueError: if any values in the data Series do not have a matching 
        code in the codes mapping

    Returns:
        pandas Series: The Series with string values replaced by numeric codes
    """
    replaced = data.replace(codes)

    invalid = replaced.loc[~replaced.isin(codes)].dropna()
    if len(invalid):
        raise ValueError(
            f'No matching code in lookup table for field {data.name}: {",".join(invalid)}'
        )
    
    return replaced.astype('Int64') #nullable int


def replace_states(
        data: DataFrame, 
        state_fields: list[str], 
        state_codes: Series | dict
    ) -> DataFrame:
    """
    Helper to replace state string values in multiple columns of a DataFrame

    Args:
        data: DataFrame containing the state fields to replace
        state_fields: list of state column names
        state_codes: pandas Series or dictionary mapping state names to numeric 
            codes

    Returns:
        The DataFrame with state fields replaced by numeric codes
    """
    replaced = {}
    for field in state_fields:
        cleaned_field = (
            data[field]
                .astype('string')
                .str.upper()
                .replace(STATES)
        )
        
        replaced[field] = replace_code(cleaned_field, state_codes)

    return DataFrame(replaced)


def replace_countries(
        data: DataFrame, 
        country_fields: list[str], 
        country_codes: Series | dict
    ) -> DataFrame:
    """
    Helper to replace country string values in multiple columns of a DataFrame

    Args:
        data: DataFrame containing the country fields to replace
        state_fields: list of country column names
        state_codes: pandas Series or dictionary mapping country names to 
            numeric codes

    Returns:
        The DataFrame with country fields replaced by numeric codes
    """
    replaced = {}
    for field in country_fields:
        cleaned_field = data[field].replace(COUNTRIES)
        replaced[field] = replace_code(cleaned_field, country_codes)

    return DataFrame(replaced)


def normalized_text(s: Series) -> Series:
    """
    Normalize a series for standardized comparison. Whitespace is stripped and
    collapsed, text is lowercased, and empty strings are converted to NA.

    Args:
        s: pandas Series of string values to normalize

    Returns:
        normalized Series 
    """
    return (
        s.astype('string').str.strip().str.lower()
         .str.replace(r'\s+', ' ', regex=True)
         .replace('', NA)
    )


def add_match_keys(df: DataFrame) -> DataFrame:
    """
    Add keys of cleaned and/or combined columns as strings to match people on

    Args:
        df: DataFrame of people, either from the permits table or the party members table

    Returns:
        DataFrame with additional match key columns: name_key, addr_key, 
        phone_key
    """
    df = df.copy()

    # Combine first and last name for a single name key
    first = normalized_text(df['First Name']).fillna('<null>')
    last = normalized_text(df['Last Name']).fillna('<null>')
    df['name_key'] = first + '|' + last

    # Permit Info table has address, state, and country fields
    if 'Address' in df:
        state = df['State'].astype('string').fillna('')
        country = df['Country'].astype('string').fillna('')
        df['addr_key'] = (
            normalized_text(df['Address']) + '|' + state + '|' + country
        )
    # Party Members has none of these
    else:
        df['addr_key'] = NA
    
    if 'Phone' in df:
        digits = df['Phone'].astype('string').str.replace(r'\D', '', regex=True)
        # ignore junk like "0"
        df['phone_key'] = digits.where(digits.str.len() >= 7)  
    else:
        df['phone_key'] = NA
    
    return df


def assign_person_keys(people: DataFrame, rules: list[list[str]]) -> Series:
    """
    Assign a numeric ID to each person in order rules of precedence. Each rule
    is a list of columns that must match exactly for two rows to be considered 
    the same person. If a row has a null in any of the rule's columns, it is 
    skipped for that rule. The first rule is the strongest, and the last rule 
    is the weakest. The returned Series has the same index as the input 
    DataFrame, and each value is the assigned person key for that row. 

    Args:
        people: DataFrame of people
        rules: List of column combinations to assign IDs by

    Returns:
        Series: Assigned person keys for each row in the input DataFrame
    """
    parent = list(range(len(people)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for cols in rules:
        valid = people.loc[people[cols].notna().all(axis=1)]
        for idx in valid.groupby(cols).groups.values():   # labels == positions
            root = find(idx[0])
            for i in idx[1:]:
                ri = find(i)
                if ri != root:
                    parent[max(ri, root)] = min(ri, root)
                    root = min(ri, root)

    return Series([find(i) for i in range(len(people))], index=people.index)


def get_table_ids(
        session, 
        model: Base, 
        n_records, 
        field_name:str='id'
    ) -> range:
    """
    Get the next n_records values in a database sequence

    Args:
        session: SQLAlchemy session
        model: SQLAlchemy model representing the table
        n_records: number of records to get IDs for
        field_name: Column name of the primary key. Defaults to 'id'.

    Returns:
        Range of IDs
    """
    column = getattr(model, field_name)
    start = session.scalar(select(func.max(column))) or 0
    
    return range(start + 1, start + n_records + 1)


def to_records(df: DataFrame) -> list[dict]:
    """
    Convert to dataframe rows to a list of dictionaries. All dtypes are converted to object so that any pandas/numpy nulls (e.g., NaT, NaN) can 
    be safelty converted None, which psycopg can handle

    Args:
        df: dataframe to convert to records

    Returns:
        A list of dictionaries, one per row, with all dtypes converted to object and nulls converted to None
    """
    return (
        df.astype(object).where(df.notna(), None)
            .to_dict('records')
    )


def sync_sequence(session: Session, schema: str, table: str, column: str):
    """
    After manually inserting values into a primary key column (e.g., id), set
    the PK's sequence to the max value in the database so that future inserts 
    will not conflict with existing values. This is a nontransactional 
    operation, so it should be done after a successful commit

    Args:
        session: SQLAlchemy session for exectuting the query
        schema: database schema to target
        table: table name
        column: column name of the primary key to sync the sequence for
    """
    # identifiers are trusted constants here, not user input
    session.execute(text(f'''
        SELECT setval(
            pg_get_serial_sequence('{schema}.{table}', '{column}'),
            (SELECT MAX({column}) FROM {schema}.{table})
        )
    '''))


def table_count(session: Session, model: Base) -> int:
    """
    Helper to get query the number of records in a table

    Args:
        session: SQLAlchemy session for executing the query
        model: The SQLAlchemy model representing the table

    Returns:
        Number of records in the table
    """
    # SELECT COUNT(*) FROM <table>
    return session.scalar(select(func.count()).select_from(model))


def report_dry_run(
        session: Session, 
        imports: list[tuple[Base, DataFrame]], 
        before: dict[str, int], 
        raw_counts: dict[str, int]
    ):
    """
    Print results of a dry run, showing number of rows in source data vs what 
    would make it into the database

    Args:
        session: SQLAlchemy session for executing queries
        imports: List of (SQLAlchemy model, pandas DataFrame) tuples
        before: Dictionary mapping table names to their row counts before 
            the import
        raw_counts: Dictionary mapping table names to their raw source 
            row counts
    """
    # Compare rows added to the DB against rows in each frame
    print(f'{"table":<20}{"raw source":>12}{"to import":>12}{"added to DB":>13}  status')
    for model, df in imports:
        name = model.__tablename__
        added = table_count(session, model) - before[name]
        ok = added == len(df)  # DB delta must match the frame exactly
        print(
            f'{name:<20}{raw_counts.get(name, "-"):>12}{len(df):>12}{added:>13}  '
            f'{"OK" if ok else "MISMATCH"}'
        )


def main(search_dir: str | PathLike, dry_run: bool=False):

    # Get the archive_dir from the app's config file. 
    environment = get_environment(__file__)
    app_config = load_config(environment)
    archive_dir = app_config.get('LEGACY_DATA_ARCHIVE')
    if not archive_dir:
        raise RuntimeError('No "LEGACY_DATA_ARCHIVE" property in config')

    archive_path = Path(archive_dir)
    if not archive_path.is_dir():
        raise FileExistsError(f'Archive directory doen\'t exist: {archive_dir}')

    archived = {p.name.lower() for p in archive_path.glob('*.mdb')}
    mdb_files = [
        f for f in Path(search_dir).glob(ACCESS_SEARCH_PATTERN)
        if f.name.lower() not in archived
    ]

    if not mdb_files:
        print('No new data found. Exiting...')
        return

    data = load_access_data(mdb_files)

    schema = SCHEMA_MAP[environment]
    engine = get_engine(
        app_config,
        access='write',
        schema=schema
    )
    session = session_maker(engine)()

    permit_info = data['Permit Info']

    # ------------------------------------------------#
    # ----------- Find duplicate permits -------------#
    # ------------------------------------------------#
    # Compare row hashes between the permits table of the current DB and the 
    #   legacy data
    permit_info['legacy_row_hash'] = permit_info.apply(row_hash, axis=1)
    query = session.query(TABLES.permits)
    db_permits = read_sql(query.statement, query.session.connection())
    new_permits = permit_info.loc[
        ~permit_info.legacy_row_hash.isin(db_permits.legacy_row_hash)
    ]
    n_new_permits = len(new_permits)
    n_existing_permits = len(permit_info) - n_new_permits
    if n_new_permits == 0:
        print(f'No new data found according to row hashes')
        return
    elif n_existing_permits > 0:
        print(f'{n_existing_permits} found. Importing {n_new_permits}...')

    # Drop any duplicates within the permit info table
    permit_info = new_permits.drop_duplicates('legacy_row_hash')

    # ------------------------------------------------#
    # -------- Replace state and country codes -------#
    # ------------------------------------------------#
    # convert state and countries to codes
    state_codes = orm_to_dataframe(
            session.query(TABLES.state_codes)
        ).set_index('short_name').code
    country_codes = orm_to_dataframe(
        session.query(TABLES.country_codes)
    ).set_index('name').code
    state_fields = ['State', 'DLState', 'Vehicle State']
    country_fields = ['Country', 'PPCountry']

    # There are two "DLState" entries that are from the UK/EU. Set them to null 
    #   because ultimately it doesn't matter
    permit_info.loc[permit_info['DLState'].isin(['UK', 'EU']), 'DLState'] = None

    permit_info[state_fields] = replace_states(permit_info, state_fields, state_codes)
    permit_info[country_fields] = replace_countries(permit_info, country_fields, country_codes)

    # ------------------------------------------------#
    # ------------ backountry_users table ------------#
    # ------------------------------------------------#
    # Drop any party members that belonged to permits that were dropped with an 
    #   inner join
    party_members = data['Party Members'].merge(
        permit_info[['Permit Number', 'year', 'from_admin']],
        on=['Permit Number', 'year', 'from_admin'],
        how='inner',
        validate='many_to_one'
    )

    # Find duplicate BC users. If their name and address from the permit table 
    #   matches exactly between years, assume it's the same person. Also assume 
    #   same name/phone combo is the same person. If the name from permit info 
    #   or party members matches in the same year, also assume it's the same 
    #   person. Otherwise, treat them as unique
    
    people = concat(
        [
            add_match_keys(permit_info).assign(source=0), # trip leaders first
            add_match_keys(party_members).assign(source=1),
        ],
        ignore_index=True,
    )

    # Get person key in order according to rules below. Rows with a null in a 
    #   rule's columns are skipped for that rule, so party members (no address 
    #   or phone) only participate through name_key + year
    people['person_key'] = assign_person_keys(people, [
        ['name_key', 'addr_key'],    # same name + address, any year
        ['name_key', 'phone_key'],   # same name + phone, any year
        ['name_key', 'year'],        # same name, same year (leaders or members)
    ])
    bc_users = (
        people
            # leaders before members, then most recent year, so the kept row has
            #   the richest and most current info
            .sort_values(
                ['source', 'year'], 
                ascending=[True, False], 
                kind='stable'
            )
            .drop_duplicates('person_key')
            .copy()
    )
    
    bc_users['id'] = get_table_ids(
        session, 
        TABLES.backcountry_users, 
        len(bc_users)
    )
    bc_user_columns = list(BC_USER_COLUMNS.values()) + ['id']

    # ------------------------------------------------#
    # ---------------- permits table -----------------#
    # ------------------------------------------------#
    permits = permit_info.copy()
    permits['permit_number'] = get_table_ids(
        session, 
        TABLES.permits, 
        len(permits),
        field_name='permit_number'
    )

    permits_columns = (
        list(PERMIT_COLUMNS.values()) + 
        ['permit_number', 'legacy_row_hash']
    )

    # ------------------------------------------------#
    # ------------- party_members table --------------#
    # ------------------------------------------------#

    # Get the new permit_number for each party member. Inner join will 
    #   drop any party_members with a null permit_number. If there were permits 
    #   that were dropped because they already exist in the database, the 
    #   permit_number will be null
    party_members = party_members.merge(
        permits[PERMIT_JOIN_FIELDS + ['permit_number']],
        on=PERMIT_JOIN_FIELDS, 
        how='inner', 
        validate='many_to_one',
    )

    # Get backcountry user ID
    # Get every (name, year) -> user id. Unique by construction, because the
    # name+year rule forces all rows sharing a name and year into one component.
    user_lookup = (
        people[['name_key', 'year', 'person_key']].drop_duplicates()
            .merge(
                bc_users[['person_key', 'id']], 
                on='person_key', 
                validate='many_to_one'
            ).rename(
                columns={'id': 'backcountry_user_id'}
            )[['name_key', 'year', 'backcountry_user_id']]
    )
    
    party_members = add_match_keys(party_members).merge(
        user_lookup, 
        on=['name_key', 'year'], 
        how='left', 
        validate='many_to_one'
    )

    # Each permit has trip leader info. Join permits to party members to mark 
    #   the ones that come from the permits table as leaders
    leaders = (
        add_match_keys(permits)[PERMIT_JOIN_FIELDS + ['name_key']]
            .assign(is_trip_leader=True)
    )
    party_members = party_members.merge(
        leaders, 
        on=PERMIT_JOIN_FIELDS + ['name_key'],
        how='left', 
        validate='many_to_one',
    )
    party_members.is_trip_leader = (
        party_members.is_trip_leader
        .fillna(False)
        .astype(bool)
    )

    # Now create ID field for party members
    party_members['id'] = get_table_ids(
        session, 
        TABLES.party_members, 
        len(party_members)
    )

    party_member_columns = (
        list(PARTY_MEMBER_COLUMNS.values()) + 
        [
            'id', 
            'backcountry_user_id',
            'permit_number',
            'is_trip_leader'
        ]
    )

    # ------------------------------------------------#
    # -------------- itineraries table ---------------#
    # ------------------------------------------------#
    itineraries = data['Itinerary']
    # The itineraries table in the legacy data has one row per permit per night.
    #   The first night of a permit/unit combo has Start and End Date columns 
    #   filled, which is all we need. The final data should have one row per 
    #   permit per unit per bc user
    itineraries = itineraries.dropna(subset='Start Date')\
        .drop_duplicates(
            # there's a small handful of complete duplicates in itinerary table
            subset=['Permit Number', 'Unit Number', 'Camp Date', 'from_admin']
        ).dropna(
            subset=ITINERARY_COLUMNS.keys(),
            how='any'
        ).merge( 
            # Merge w/ inner join drops itineraries w/o matching party members
            # Also gets party_member_id and permit_number
            party_members[PERMIT_JOIN_FIELDS + ['id']],
            on=PERMIT_JOIN_FIELDS
        ).rename(columns={'id': 'party_member_id'})
    
    itinerary_columns = list(ITINERARY_COLUMNS.values()) + ['party_member_id']

    # ------------------------------------------------#
    # ----------------- brfcs table ------------------#
    # ------------------------------------------------#
    brfcs = data['BRFCs']
    latest = (
        brfcs
            .sort_values('year')
            .drop_duplicates('BRFC#', keep='last')
            .set_index('BRFC#')
    )
    active = (
        (latest.year == latest.year.max()) & 
        latest.DeskInventory.fillna(False).astype(bool)
    )
    brfcs['brfc_status_code'] = (
        brfcs['BRFC#']
            .map(active) # map first to align index
            .map({
                True: 1,  # = active
                False: -2 # = other
            })
    )
    brfcs = (
         brfcs
            # Sort by comments, then descending year. .drop_duplicates() will take the first one, so if there are comments, this will get the most recent record with a comment (if there is one)
            .assign(no_comment=brfcs.Comments.isna()) #helper column for sorting
            .sort_values(['no_comment', 'year'], ascending=[True, False])
            .drop_duplicates(subset='BRFC#')
            .sort_values('BRFC#') # reorder by bear can number
    )
    
    # Drop any BRFCs that already exist in the db
    query = session.query(TABLES.brfcs)
    db_brfcs = read_sql(query.statement, query.session.connection())

    new_brfcs = brfcs.loc[~brfcs['BRFC#'].isin(db_brfcs.brfc_number)]
    
    n_new_brfcs = len(new_brfcs)
    n_existing_brfcs = len(brfcs) - n_new_brfcs
    if n_new_brfcs == 0:
        print(f'No new BRFCs found according to BRFC number')
    elif n_existing_brfcs > 0:
        print(f'{n_existing_brfcs} found. Importing {n_new_brfcs}...')
    brfcs = new_brfcs.copy()

    brfcs['id'] = get_table_ids(session, TABLES.brfcs, len(brfcs))

    brfc_columns = (
        list(BRFC_COLUMNS.values()) + 
        [
            'id', 
            'brfc_status_code'
        ]
    )

    # ------------------------------------------------#
    # ------------ brfc_checkouts table --------------#
    # ------------------------------------------------#
    brfc_checkouts = data['BRFC Checkout History']
    brfc_checkouts = brfc_checkouts.merge(
        permits[PERMIT_JOIN_FIELDS + ['permit_number']],
        on=PERMIT_JOIN_FIELDS,
        how='inner',
        validate='many_to_one',
    )
    brfc_ids = (
        concat([
            brfcs.rename(columns=BRFC_COLUMNS), 
            db_brfcs
        ])[['brfc_number', 'id']]
        .rename(columns={'id': 'brfc_id'})
    )
    brfc_checkouts = brfc_checkouts.merge(
        brfc_ids,
        left_on='BRFC Number',
        right_on='brfc_number',
        how='inner',
        validate='many_to_one'
    )

    brfc_checkout_columns = (
        list(BRFC_CHECKOUT_COLUMNS.values()) + ['permit_number', 'brfc_id']
    )

    # ------------------------------------------------#
    # ---------------- import data -------------------#
    # ------------------------------------------------#
    # Rename and reindex tables at the end
    bc_users = bc_users.rename(columns=BC_USER_COLUMNS)\
        .reindex(columns=bc_user_columns)
    permits = permits.rename(columns=PERMIT_COLUMNS)\
        .reindex(columns=permits_columns)
    party_members = party_members.rename(columns=PARTY_MEMBER_COLUMNS)\
        .reindex(columns=party_member_columns)
    itineraries = itineraries.rename(columns=ITINERARY_COLUMNS)\
        .reindex(columns=itinerary_columns)
    brfcs = brfcs.rename(columns=BRFC_COLUMNS)\
        .reindex(columns=brfc_columns)
    brfc_checkouts = brfc_checkouts.rename(columns=BRFC_CHECKOUT_COLUMNS)\
        .reindex(columns=brfc_checkout_columns)
    
    # Record the import
    batch = LegacyImport(
        source_directory=str(search_dir),
        source_files=[f.name for f in mdb_files]
    )
    session.add(batch)
    session.flush()

    # Add import ID to each primary table
    permits['legacy_import_id'] = batch.id
    brfcs['legacy_import_id'] = batch.id
    bc_users['legacy_import_id'] = batch.id

    imports = [
        (TABLES.backcountry_users, bc_users),
        (TABLES.permits, permits),
        (TABLES.brfcs, brfcs),
        (TABLES.party_members, party_members),
        (TABLES.itineraries, itineraries),
        (TABLES.brfc_checkouts, brfc_checkouts),
    ]

    # Snapshot DB row counts before inserting
    before = {
        model.__tablename__: table_count(session, model) 
        for model, _ in imports
    }
    # Raw legacy row counts, for eyeballing how many rows were dropped or merged
    # (users have no single source table, so they show "-")
    raw_counts = {
        'permits':        len(data['Permit Info']),
        'brfcs':          len(data['BRFCs']),
        'party_members':  len(data['Party Members']),
        'itineraries':    len(data['Itinerary']),
        'brfc_checkouts': len(data['BRFC Checkout History']),
    }

    for model, df in imports:
        n_records = len(df)
        if n_records:
            # insert records
            session.execute(insert(model), to_records(df))

    if dry_run:
        report_dry_run(session, imports, before, raw_counts)
        session.rollback()
    else:
        session.commit()

        # Set sequence nextval because the columns are set above rather than 
        #   automatically incremented. setval() is explicitly nontransactional. 
        #   Do this after a successful commit because sync_sequence() will 
        #   always set the next value to the max + 1 of the sequence. So even 
        #   if there's nothing to commit, the execution is harmless
        for table_name, column in [
            ('backcountry_users', 'id'),
            ('permits', 'permit_number'),
            ('brfcs', 'id'),
            ('party_members', 'id'),
        ]:
            sync_sequence(session, schema, table_name, column)

        # Copy files to 
        for mdb in mdb_files:
            shutil.copy(mdb, archive_dir)



if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('search_dir',  help='Directory to search for data in')

    parser.add_argument(
        '--dry-run', 
        action='store_true', 
        help='Print summary of what would be imported, but do not commit to the database')
    
    args = parser.parse_args()
    sys.exit(main(args.search_dir, dry_run=args.dry_run))


