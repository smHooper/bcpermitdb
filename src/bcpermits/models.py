from datetime import datetime
import enum
from functools import partial
from sqlalchemy import (
    Column,
    Enum,
    true, 
    false,
    ForeignKey,
    func, 
    INTEGER, 
    CHAR,
    VARCHAR, 
    BOOLEAN
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.dialects.postgresql import (
    ARRAY,
    DATE,
    TEXT, 
    TIMESTAMP
)
from .db import (
    Base,
    CodeMixin,
    MetadataMixin
)

model_dict = lambda: {
    mapper.class_.__tablename__: mapper.class_ 
    for mapper in Base.registry.mappers
}

class DotDict(dict):
    """
    dot.notation access to dictionary attributes
    from https://stackoverflow.com/a/23689767
    """
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__
    __delattr__ = dict.__delitem__


class ConfigDataType(enum.Enum):
    string = 'string'
    integer = 'integer'
    float = 'float'
    boolean = 'boolean'
    date = 'date'


class Config(Base):
    __tablename__ = 'config'

    id =            Column(INTEGER, primary_key=True)
    property_name = Column(VARCHAR(50), unique=True, nullable=False)
    data_type =     Column(
                        Enum(
                            ConfigDataType,
                            # set the TYPE name
                            name='config_data_type', 
                            # store the enum *values* rather than member names
                            values_callable=lambda e: [m.value for m in e],
                        ),
                        nullable=False,
                    )
    value =         Column(VARCHAR(255))
    display_name =  Column(VARCHAR(255))
    sort_order =    Column(INTEGER)
    is_editable =   Column(BOOLEAN, nullable=False, server_default=true())
    is_array =      Column(BOOLEAN, nullable=False, server_default=false())


ForeignKeyCascade = partial(ForeignKey, ondelete='CASCADE')
ForeignKeyRestrict = partial(ForeignKey, ondelete='RESTRICT')

class UserRoleCode(Base, CodeMixin):
    __tablename__ = 'user_role_codes'

class UserStatusCode(Base, CodeMixin):
    __tablename__ = 'user_status_codes'

class StateCode(Base, CodeMixin):
    __tablename__ = 'state_codes'
    short_name = Column(CHAR(2))

class CountryCode(Base, CodeMixin):
    __tablename__ = 'country_codes'
    short_name = Column(CHAR(2))

class BRFCStatusCode(Base, CodeMixin):
    __tablename__ = 'brfc_status_codes'

class User(Base):
    __tablename__ = 'users'

    id =                Column(INTEGER, primary_key=True)
    ad_username =       Column(VARCHAR(50))
    first_name  =       Column(VARCHAR(50))
    last_name   =       Column(VARCHAR(50))
    user_role_code =    Column(INTEGER, ForeignKeyRestrict(UserRoleCode.code))
    user_status_code =  Column(INTEGER, ForeignKeyRestrict(UserStatusCode.code))
    hashed_password =   Column(VARCHAR(100))
    email_address =     Column(VARCHAR(50))
    

class BackcountryUnit(Base):
    __tablename__ = 'backcountry_units'

    unit_number =       Column(INTEGER, primary_key=True, autoincrement=False)
    unit_name =         Column(VARCHAR(100))
    quota =             Column(INTEGER)
    permit_required =   Column(BOOLEAN)

class LegacyImport(Base):
    __tablename__ = 'legacy_imports'

    id =                Column(INTEGER, primary_key=True)
    imported_at =       Column(
                            TIMESTAMP, 
                            nullable=False, 
                            server_default=func.now()
                        )
    source_directory =  Column(TEXT)
    source_files: Mapped[list[str]] = mapped_column(ARRAY(TEXT))


class BackcountryUser(Base, MetadataMixin):
    __tablename__ = 'backcountry_users'

    id =                Column(INTEGER, primary_key=True)
    first_name =        Column(VARCHAR(50))
    last_name =         Column(VARCHAR(50))
    email =             Column(VARCHAR(100))
    phone_number =      Column(VARCHAR(50))
    address_1 =         Column(VARCHAR(100))
    address_2 =         Column(VARCHAR(100))
    city =              Column(VARCHAR(50))
    state_code =        Column(INTEGER, ForeignKeyRestrict(StateCode.code))
    country_code =      Column(INTEGER, ForeignKeyRestrict(CountryCode.code))
    postal_code =       Column(VARCHAR(50))
    drivers_license_number =\
                        Column(VARCHAR(50))
    drivers_license_state_code=\
                        Column(INTEGER, ForeignKeyRestrict(StateCode.code))
    passport_number =   Column(VARCHAR(50))
    passport_country_code =\
                        Column(INTEGER, ForeignKeyRestrict(CountryCode.code))
    legacy_import_id =  Column(INTEGER, ForeignKeyCascade(LegacyImport.id))

class Permit(Base, MetadataMixin):
    __tablename__ = 'permits'

    permit_number =     Column(INTEGER, primary_key=True)
    legacy_permit_number =\
                        Column(INTEGER) # old database has duplicates
    is_admin =          Column(BOOLEAN, server_default=false())
    exclude_from_quota = Column(BOOLEAN, server_default=false())
    license_plate =     Column(VARCHAR(50))
    license_plate_state_code =\
                        Column(INTEGER, ForeignKeyRestrict(StateCode.code))
    vehicle_color =     Column(VARCHAR(50))
    vehicle_make =      Column(VARCHAR(50))
    vehicle_model =     Column(VARCHAR(50))
    parking_location =  Column(VARCHAR(100))
    party_size =        Column(INTEGER)
    tent_colors =       Column(VARCHAR(100))
    is_bikepacking =    Column(BOOLEAN, server_default=false())
    bike_descriptions = Column(VARCHAR(255))
    is_packrafting =    Column(BOOLEAN, server_default=false())
    packraft_descriptions =\
                        Column(VARCHAR(255))
    is_mountaineering = Column(BOOLEAN, server_default=false())
    has_own_brfc =      Column(BOOLEAN, server_default=false())
    emergency_contact_name =\
                        Column(VARCHAR(100))
    emergency_contact_phone =\
                        Column(VARCHAR(50))
    emergency_contact_city =\
                        Column(VARCHAR(50))
    emergency_contact_state_code =\
                        Column(INTEGER, ForeignKeyRestrict(StateCode.code))
    emergency_contact_country_code =\
                        Column(INTEGER, ForeignKeyRestrict(CountryCode.code))
    comments_printed =  Column(TEXT)
    comments_not_printed =\
                        Column(TEXT)
    issued_by =         Column(VARCHAR(50))
    is_flagged =        Column(BOOLEAN)
    flagged_reason =    Column(TEXT)
    # for finding duplicates between legacy data and current database
    legacy_row_hash =   Column(VARCHAR(100))
    legacy_import_id =  Column(INTEGER, ForeignKeyCascade(LegacyImport.id))

class BRFC(Base, MetadataMixin):
    __tablename__ = 'brfcs'

    id =                Column(INTEGER, primary_key=True)
    # Don't use brfc_number as PK because there's no guarantee that the number 
    #   on a bear can is actually unique
    brfc_number =       Column(VARCHAR(50))
    brfc_status_code =  Column(INTEGER, ForeignKeyRestrict(BRFCStatusCode.code))
    date_added =        Column(
                            DATE, 
                            default=datetime.now, 
                            server_default=func.current_date()
                        )
    date_decommissioned =\
                        Column(DATE)
    comments =          Column(TEXT)
    legacy_import_id =  Column(INTEGER, ForeignKeyCascade(LegacyImport.id))
    

class BRFCCheckout(Base, MetadataMixin):
    __tablename__ = 'brfc_checkouts'

    id =                Column(INTEGER, primary_key=True)
    brfc_id =           Column(INTEGER, ForeignKeyCascade(BRFC.id))
    permit_number =     Column(INTEGER, ForeignKeyCascade(Permit.permit_number))
    is_longterm =       Column(BOOLEAN, server_default=false())
    backcountry_user_id =\
                        Column(INTEGER, ForeignKeyCascade(BackcountryUser.id))
    checkout_date =     Column(
                            DATE, 
                            default=datetime.now, 
                            server_default=func.now()
                        )
    checkin_date =      Column(DATE)
    # Rather than transalte legacy BRFC numbers to IDs, just preserve the 
    #   history without referential integrity
    legacy_brfc_number =Column(VARCHAR(5))

class PartyMember(Base, MetadataMixin):
    __tablename__ = 'party_members'

    id =                Column(INTEGER, primary_key=True)
    permit_number =     Column(
                            INTEGER, 
                            ForeignKeyCascade(Permit.permit_number), 
                            nullable=False
                        )
    backcountry_user_id = Column(
                            INTEGER, 
                            ForeignKeyCascade(BackcountryUser.id), 
                            nullable=False
                        )
    return_date =       Column(DATE)
    checked_in_by =     Column(VARCHAR(50))
    is_trip_leader =    Column(BOOLEAN)

class Itinerary(Base, MetadataMixin):
    __tablename__ = 'itineraries'

    id =                Column(INTEGER, primary_key=True)
    party_member_id =   Column(
                            INTEGER, 
                            ForeignKeyCascade(PartyMember.id), 
                            nullable=False
                        )
    backcountry_unit_number = Column(
                            INTEGER, 
                            ForeignKey(BackcountryUnit.unit_number), 
                            nullable=False
                        )
    start_date =        Column(DATE, nullable=False)
    end_date =          Column(DATE, nullable=False)


class BackcountryOrientation(Base, MetadataMixin):
    __tablename__ = 'backcountry_orientations'

    id =                Column(INTEGER, primary_key=True)
    backcountry_user_id = Column(
                            INTEGER, 
                            ForeignKeyCascade(BackcountryUser.id), 
                            nullable=False
                        )
    video_date =        Column(DATE, nullable=False)
    safety_talk_date =  Column(DATE, nullable=False)
    safety_talk_ranger =\
                        Column(VARCHAR(50), nullable=False)


TABLES = DotDict(model_dict())