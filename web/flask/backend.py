import os
import re
import traceback
import base64
import secrets
import string
import shutil

import bcrypt
from io import BytesIO
from pandas import concat, DataFrame, ExcelWriter, read_sql, Series
from zipfile import ZipFile, ZIP_DEFLATED
from pypdf import PdfReader, PdfWriter
from datetime import datetime
from uuid import uuid4

from flask import (
    abort,
    Flask, 
    has_request_context, 
    json, 
    jsonify, 
    render_template, 
    request, 
    Response,
    send_from_directory,
)
from flask_mail import Mail, Message

import logging
from logging.config import dictConfig

from sqlalchemy import (
    asc,
    case,
    desc,
    select,
    text as sqlatext
)
from sqlalchemy.sql.expression import func as sqlafunc
from sqlalchemy.orm import Session
# from sqlalchemy.orm import MappedClassProtocol //sqla 2.0 only
from typing import Any
from werkzeug.datastructures import FileStorage

# bcpermits modules
#from audit import Audit
from bcpermits.config import (
    get_environment, 
    load_config, 
    SCHEMA_MAP
)
import bcpermits.db as dbutils
import bcpermits.query as bcquery
from bcpermits.models import TABLES


# Asynchronously load weasyprint because it takes forever and it should only block when it's needed (exporting PDFs)
import threading
import importlib

# File extensions that the browser can open (rather than just provide 
#   a download)
IN_BROWSER_EXTENSIONS = {'.pdf'}

def load_weasyprint():
    global weasyprint
    weasyprint = importlib.import_module('flask_weasyprint')

# Initiate the parallel thead to import flask_weasyprint
weasyprint_thread = threading.Thread(target=load_weasyprint)
weasyprint_thread.start()

def wait_for_weasyprint():
    '''
    Helper function to wait for weasyprint to load for endpoints that require it
    '''
    weasyprint_thread.join()

app_name = __name__
environment = get_environment(__file__)
app_config = load_config(environment)

# Establish global scope sessionmakers to reuse at the function scope
schema = SCHEMA_MAP[environment]
read_engine = dbutils.get_engine(app_config, access='read', schema=schema)
write_engine = dbutils.get_engine(app_config, access='write', schema=schema)
ReadSession = dbutils.session_maker(read_engine)
WriteSession = dbutils.session_maker(write_engine)

###### Add configuration from DB #######
def get_config_from_db() -> dict:
    """
    Retrieve saved configuration values for the web app from the 'config' table
    and save it to the flask config
    """
    db_config = {}		
    
    # helper function to convert DB values (which are all strings) to the proper data type
    def convert_value(value, data_type):
        return (
            float(value) if data_type == 'float' else  
            int(value) if data_type == 'integer' else
            value
        )

    with ReadSession() as session:
        #cursor = conn.execute('TABLE config');
        result = session.query(TABLES.config)
        for row in result:
            data = bcquery.orm_to_dict(row)
            data_type = data['data_type']
            property_name = data['property_name']
            value = data['value']
            try:
                converted_value = (
                    [
                        convert_value(v.strip(), data_type) 
                        for v in value.split(',')
                    ]
                    if data['is_array'] 
                    else convert_value(value, data_type)
                )
            except:
                raise ValueError(
                    f'''Invalid value for property "{property_name}" with''' f''' data type "{data_type}": {value} '''
                )
            
            # Save value in Flask config and in a dict to return for the web app
            db_config[property_name] = converted_value
            app_config[property_name] = converted_value # from global scope

    return db_config

# Call the function
get_config_from_db()

###### Enable logging #####
log_dir = os.path.join(os.path.dirname(__file__), 'logs')
if not os.path.isdir(log_dir):
    os.mkdir(log_dir)

class RequestLoggingFormatter(logging.Formatter):
    """
    Configure a custom formatter to include request information
    """
    def format(self, record):
        if has_request_context():
            record.url = request.url
            record.remote_addr = request.remote_addr
            record.user = request.remote_user
            record.request_data = (
                '**ommitted**' if request.url.endswith('checkPassword') else 
                json.dumps(request.form)
            )
        else:
            record.url = None
            record.remote_addr = None
            record.user = None
            record.request_data = None
        return super().format(record)


def configure_logging(app_name, log_dir):
    
    # If the config file doesn't have a specific property set for error notification 
    #	recipients, just send them to the DB admin
    error_recipients = (
        app_config.get('ERROR_NOTIFICATION_RECIPIENTS') or 
        app_config.get('db_admin_email')
    )
    # And since the recipients could be a string or list, make sure it's a list
    if not isinstance(error_recipients, list):
        error_recipients = str(error_recipients).split(',')
    
    logging_config = {
        'version': 1,
        'formatters': {
            'default': {
                'datefmt': '%B %d, %Y %H:%M:%S %Z',
            },
        },
        'handlers': {
            # Configure a logger that will create a new file each day
            #	Only 100 logs will be saved before they oldest one is deleted
            'file': {
                'class': 'logging.handlers.TimedRotatingFileHandler',
                'filename': os.path.join(log_dir, 'flask.log'),
                'when': 'D',
                'interval': 1,
                'backupCount': 100,
                'formatter': 'default',
                'level': 'INFO'
            },
            # # Logger for email notifications of Python errors
            # 'email': {
            #     'class': 	'logging.handlers.SMTPHandler',
            #     'level': 	'ERROR',
            #     'mailhost': app_config['MAIL_SERVER'],
            #     'fromaddr': f'ClimberDB Error Notifications <{app_name}.{environment}-notifications@nps.gov>',
            #     'toaddrs':	error_recipients,
            #     'subject':	f'An error occurred with the {app_name} app'
            # }
        },
        'root': {
            'level': 'INFO',
            'handlers': ['file']#, 'email'],
        }
    }

    dictConfig(logging_config)

    line_separator = '-' * 150 
    file_formatter = RequestLoggingFormatter(line_separator + 
        '\n[%(asctime)s] %(user)s requested %(url)s from %(remote_addr)s\n' 
        'with POST data %(request_data)s\n'
        '%(levelname)s in %(module)s message:\n %(message)s\n' +
        line_separator
    )

    email_formatter = RequestLoggingFormatter(
        'Time: %(asctime)s\n'
        'User: %(user)s\n'
        'URL: %(url)s\n'
        'Remote Address: %(remote_addr)s\n'
        'Logger name: %(name)s\n'
        '\n'
    )

    root_logger = logging.root
    root_logger.handlers[0].setFormatter(file_formatter) # file
    # root_logger.handlers[1].setFormatter(email_formatter) # email


# Configure logging before initializing the Flask instance because Flask will 
#	otherwise create its own default_logger if a logger doesn't already exist
#	according to the docs: https://flask.palletsprojects.com/en/stable/logging/
configure_logging(app_name, log_dir)

###### Initialize app #####
app = Flask(app_name)

@app.errorhandler(500)
def internal_server_error(error):
    """
    Capture errors in both logs and server responses. Errors get automatically 
    logged, but send a response back to the client as well
    """
    try:
        # POST
        request_data = request.get_json(silent=True)
    except Exception:
        # GET
        request_data = None#request.view_args 

    return (
        'ERROR: Internal Server Error.<br>' 
        + traceback.format_exc() 
        # + '<br><br>request: ' 
        # + request_data
    )

####### Load config #####
if not app.config.from_mapping(app_config):
    raise IOError(f'Could not read CONFIG_FILE: {dbutils.CONFIG_FILE}')


######### Row-level PII access auditing ##################
# audit_schema = 'audit' if schema == 'public' else f'audit_{schema}'
# audit_engine = dbutils.get_engine(access='audit', schema=audit_schema)
# auditor = Audit(
#     app,
#     engine=audit_engine,  
#     app_name='climberdb',
#     key_columns={'climber_id': 'climbers', 'expedition_member_id': 'expedition_members'},
#     id_tables={'climbers', 'expedition_members', 'emergency_contacts', 'communication_devices'},
#     audit_schema=audit_schema
# )

def select_source(request_data):
    if request_data.get('sql'):
        return 'sql'
    names = request_data.get('tables') or {*(request_data.get('where') or {}), *(request_data.get('select') or {})}
    return ','.join(sorted(names))


##### Get DB model in app's global scope ####
#tables = dbutils.TABLES

def get_content_dir(dirname='exports'):
    app_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.normpath(os.path.join(app_dir, '..', dirname))


def get_random_string(length=8):
    alphabet = string.ascii_letters + string.digits
    return ''.join(secrets.choice(alphabet) for i in range(length))



# disable caching (this doesn't seem to work for some reason)
#app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0
@app.after_request
def add_header(response):
    '''
       Add headers to force n
    '''
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers["Expires"] = "0"
    response.headers['Cache-Control'] = 'public, max-age=0'

    return response

###############################################
# ------------- Helper functions ------------ #
###############################################

def validate_password(username, password):	

    hashed_password = ''
    users_table = TABLES.users
    with ReadSession() as session:
        result = (
            session.query(users_table)
                .where(users_table.ad_username == username)
                .first()
        )
        # If the result is an empty list, the user doesn't exist
        if not result:
            raise ValueError(f'Password query failed because user {username} does not exist')
        # if the result is None, this is a new user whose password isn't set
        hashed_password = (result.hashed_password or '').encode('utf-8')
        if not hashed_password:
            # return false so the client knows whatever was entered isn't the 
            #	same as the password in the db
            return False 

    # Check password
    return bcrypt.checkpw(password.encode('utf-8'), hashed_password)


#---- global properties for all templates ----#
@app.context_processor
def get_global_properties():
    return {
        'current_date': datetime.now().strftime('%B %#d, %Y'),
        'db_admin_email': app_config['db_admin_email']
    }

# Disable caching for dynamic files
@app.after_request
def add_header(response):
    # response.cache_control.no_store = True
    if 'Cache-Control' not in response.headers:
        response.headers['Cache-Control'] = 'no-store'
    return response


###############################################
# -------------- endpoints ------------------ #
###############################################
@app.route('/flask/test/error', methods=['POST'])
def test_error_logging() -> bool:
    data = request.get_json()
    if data.get('test_client_secret') == app.config['TEST_CLIENT_SECRET']:
        raise IOError('test error')

    return True

@app.route('/flask/environment', methods=['GET'])
def get_environment() -> str:
    return environment

@app.route('/flask/config', methods=['GET', 'POST'])
def db_config_endpoint():
    return get_config_from_db()

@app.route('/flask/config/test')
def config_test():
    return jsonify({k: v for k,v in dict(app_config).items() if isinstance(v, str)})


# -------------- User Management ---------------- #
def query_user_info(username):
    """
    Helper function to get DB user info using AD username 
    """

    users_table = TABLES.users;
    statement = select(
            users_table.id,
            users_table.user_role_code,
            users_table.user_status_code,
            users_table.first_name,
            users_table.last_name,
            users_table.email_address,
            users_table.ad_username
        ).where(
            users_table.ad_username == username
        )

    # If this is the dev environment, make sure the user is a super user
    if environment != 'prod':
        statement.where(users_table.user_role_code == 4) 

    with ReadSession() as session:
        result = bcquery.select_result_to_dict(session.execute(statement))
    # If the result is empty, the user doesn't exist
    if len(result) == 0:
        return json.dumps({'ad_username': username, 'user_role_code': None, 'user_status_code': None})
    else:
        return result[0]


# Get username and role
@app.route('/flask/user_info', methods=['POST'])
def get_user_info():
    username = ''
    try:
        # strip domain ('nps') from username, and make sure it's all lowercase
        username = re.sub(r'^.+\\', '', request.remote_user).lower()
    except:
        return 'ERROR: no auth_user'
    if not username:
        return 'ERROR: no auth_user'

    data = request.form
    if 'client_secret' in data:
        if data['client_secret'] == app.config['TEST_CLIENT_SECRET']:
            username = 'test'
        else:
            return json.dumps({'ad_username': username, 'user_role_code': None, 'user_status_code': None})

    return query_user_info(username)


# Set user password
@app.route('/flask/set_password', methods=['POST'])
def set_password():
    data = request.get_json()
    old_password = data['old_password'] if 'old_password' in data else ''
    username = data['username']
    
    # If the user's old password is wrong, return false
    if old_password:
        if not validate_password(username, old_password):
            return jsonify(False)

    # encrypt the new password
    new_password = data['new_password']
    salt = bcrypt.gensalt()
    hashed_password = bcrypt.hashpw(new_password.encode('utf-8'), salt)
    
    # Update db
    with WriteSession() as session:
        user = (
            session.query(TABLES.users)
                .where(TABLES.users.ad_username == username)
                .first()
        )
        user.hashed_password = hashed_password.decode()
        user.user_status_code = 2 # set to active
        session.commit()

    return jsonify(True)


# check user password
@app.route('/flask/check_password', methods=['POST'])
def check_password():
    # Get user input
    data = request.get_json()
    user_input = data['client_password']
    username = data['username']

    # Check if the password is right
    is_valid = validate_password(username, user_input)

    return jsonify(is_valid)

# -------------- User Management ---------------- #


#--------------- Email notifications ---------------------#
def get_email_logo_base64(): 
    """ Helper method to get logo image data for email messages """
    with open('assets/imgs/bcpermits_icon_100px.jpg', 'rb') as f:
        return base64.b64encode(f.read()).decode('utf-8')

def send_password_email(request_data, html, text=''):
    """
    Helper function to send password reset or account activation email
    """
    username = request_data['username']
    user_info = query_user_info(username)
    if 'email_address' not in user_info:
        raise RuntimeError(f''' '{username}' is not a valid username''')
    else:
        email_address = user_info['email_address']
        if not email_address:
            raise RuntimeError(f'''No email address found for user '{username}' ''')

    mailer = Mail(app)
    msg = Message(
        subject=request_data['heading_title'],
        recipients=[email_address],
        body=text,
        html=html,
        reply_to=app_config['db_admin_email']
    )
    mailer.send(msg)

def render_email(template_base, **data):
    return (
        render_template(f'{template_base}.html', **data),
        render_template(f'{template_base}.txt', **data),
    )

def get_url_root(url_root) -> str:
    """
    Helper function to sanitize the URL root to always return a URL for 
    the prod site, even if the request is coming from dev or test. This 
    prevents users from receiving a link to anything but prod in an 
    activation or password reset email, even if it was sent from the 
    something other than prod
    """
    prod_port = str(app.config['PROD_PORT_NUMBER'])
    url_root = re.sub(
        r':\d{4}$', 
        f':{prod_port}', 
        request.url_root.strip('/')
    )
    
    return url_root


# This endpoint sends an activation notification to a user whose account was just created by an admin
@app.route('/flask/notifications/account_activation', methods=['POST'])
def send_account_request():
    data = request.get_json()

    if not 'user_id' in data:
        raise ValueError('BAD REQUEST. No user_id given')
    if not 'username' in data:
        raise ValueError('BAD REQUEST. No username given')

    user_id = data['user_id']
    data['logo_base64_string'] = 'data:image/jpg;base64,' + get_email_logo_base64()	
    data['button_url'] = f'''{app.config.get('PROD_URL_ROOT') or get_url_root(request.url_root)}/index.html?activation=true&id={user_id}'''
    data['button_text'] = 'Activate Account'
    data['heading_title'] = 'Activate your Denali Climbing Permit Portal account'

    html = render_template('email_notification_activation.html', **data)

    send_password_email(data, html)

    return 'true';


# reset password
# This endpoint sends a password reset email to a user
@app.route('/flask/notifications/reset_password', methods=['POST'])
def send_reset_password_request():
    data = request.get_json()

    if not 'user_id' in data:
        raise ValueError('BAD REQUEST. No user_id given')
    if not 'username' in data:
        raise ValueError('BAD REQUEST. No username given')

    user_id = data['user_id']
    data['logo_base64_string'] = 'data:image/jpg;base64,' + get_email_logo_base64()	
    data['button_url'] = f'''{app.config.get('PROD_URL_ROOT') or get_url_root(request.url_root)}/index.html?reset=true&id={user_id}'''
    data['button_text'] = 'Reset Password'
    data['heading_title'] = 'Reset Denali Backcountry Permit Portal account password'

    html, text = render_email('email_notification_reset_password', **data)
    
    send_password_email(data, html, text=text)

    try:
        # Set the user's status to 'Inactive'
        with WriteSession() as write_session:
            user = write_session.get(TABLES.users, user_id)
            user.user_status_code = 1 # set to inactive
            write_session.commit()
    except Exception as e:
        raise RuntimeError(f'Failed to update user status with error: {e}')

    return 'true'

#--------------- Email notifications ---------------------#


#--------------- File downloads ---------------#
def serve_local_file(
        directory: str, 
        server_filename: str, 
        display_name: str, 
        as_attachment: bool
    ) -> Response:
    """
    Serve a file as binary data but tell the browser to trust the file type and 
    not infer it
    """
    response = send_from_directory(
        directory,
        server_filename,
        download_name=display_name,
        as_attachment=as_attachment
    )
    # Tell the browser to trust the content type from the header and not guess
    response.headers['X-Content-Type-Options'] = 'nosniff'

    return response

# To log access to files, all requests for files stored on the server come 
#   through flask
@app.route('/flask/files/<token>', methods=['GET'])
def download_file(token):
    info = auditor.record_download(token)
    directory = get_content_dir(
        'exports' 
        if info['file_type'] == 'export' 
        else 'attachments'
    )
    ext = os.path.splitext(info['stored_name'])[1].lower()
    
    return serve_local_file(
        directory, 
        info['stored_name'],
        info['display_name'],
        as_attachment=ext not in IN_BROWSER_EXTENSIONS, 
    )

#--------------- File downloads ---------------#


#--------------- Reports ---------------------#
def create_export_record(ext, display_name, contains_pii, entities=None):
    """
    Helper to log the file access
    """
    token, stored_name = auditor.register_file(
        display_name, 
        ext, 
        contains_pii, 
        entities=entities
    )
    
    return token, os.path.join(get_content_dir('exports'), stored_name)


def render_pdf(template_name: str, data: dict):
    """

    """
    # Get HTML string
    html = render_template(f'{template_name}.html', **data)

    cleaned_expedition_name = re.sub(r'\W', '_', data['expedition_name'])
    display_name = f'{template_name}_{cleaned_expedition_name}.pdf'

    # wait until the last moment to block for weasyprint to load
    wait_for_weasyprint()

    # return HTML as PDF binary data
    html = weasyprint.HTML(string=html)

    # Log the export
    token, server_file_path = create_export_record(
        '.pdf', 
        display_name, 
        True, # all html reports have PII
        entities=json.loads(data['pii_entity_ids'])
    )

    # write to disk as PDF
    html.write_pdf(server_file_path)

    # return the flask download endpoint for the file to funnel access 
    #	through flask
    return f'flask/files/{token}'


@app.route('/flask/reports/confirmation_letter', methods=['POST'])
def get_confirmation_letter():
    data = dict(request.form)

    # For some stupid reason, the array comes in as a single value, so I encode it as a 
    #	JSON string client side and it needs to be decoded here
    data['climbers'] = json.loads(data['climbers'])
    
    # Reformat date to be more human-readable
    data['planned_departure_date'] = datetime.strptime(
            data['planned_departure_date'], '%Y-%m-%d %H:%M'
        ).strftime('%B %#d, %Y')
    
    return render_pdf('confirmation_letter', data)


@app.route('/flask/reports/registration_card', methods=['POST'])
def get_registration_card():
    data = dict(request.form)

    # For some stupid reason, the array comes in as a single value, so I encode it as a 
    #	JSON string client side and it needs to be decoded here
    data['climbers'] = json.loads(data['climbers'])
    data['routes'] = json.loads(data['routes'])
    for prop in data:
        if prop.endswith('_date') and data[prop]:
            data[prop] = datetime.strptime(
                    data[prop], '%Y-%m-%d %H:%M'
                ).strftime('%#m/%#d/%Y')
    data['checkmark_character'] = '\u2714';

    return render_pdf('registration_card', data)




@app.route('/flask/reports/special_use_permit', methods=['POST'])
def export_special_use_permit():
    """
    Endpoint to export Special Use Permit(s) for one or more expedition members.
    
    Request data parameters include:
    permit_data: per exp. member info that's easier to get client-side
    export_type: value is either 'merged' or 'multiple' which indicates whether 
        a single merged PDF should be created or a zip file of multiple 
        individual PDFs should be returned
    expedition_id: The expedition database ID. This is only required so thatPDFs
        for can include the ID in the filename in case this multiple files for 
        climbers/expeditions with the same name exist in the exports directory

    response: path the PDF or zip file
    """

    # permit_data is data per exp. member that's easier to get client-side
    permit_data = json.loads(request.form['permit_data'])
    export_type = request.form['export_type'] # mutliple PDFs or a single merged PDF
    expedition_id = request.form['expedition_id']
    expedition_name = request.form['expedition_name']

    climbers_missing_country = []

    # Query data from DB
    expedition_member_ids = permit_data.keys()
    with ReadSession() as session:
        view = TABLES['special_use_permit_view']
        result = (
            session.query(view)
                .where(
                    view.expedition_member_id.in_(expedition_member_ids)
                )
        )

    # Get PDF template
    sup_permit_filename = app.config['SUP_PERMIT_FILENAME']
    template_path = os.path.join(get_content_dir('assets'), sup_permit_filename)
    with open(template_path, 'rb') as f:       
        template_bytes = f.read()

    def fill_permit(member_data: dict) -> bytes:
        writer = PdfWriter()
        writer.clone_document_from_reader(PdfReader(BytesIO(template_bytes)))
        writer.update_page_form_field_values(writer.pages[0], member_data)
        buf = BytesIO()
        writer.write(buf)

        return buf.getvalue()

    permits = []
    climber_ids = set()
    for row in result:
        member_id = str(row.expedition_member_id)
        member_data = dict(
            **permit_data[member_id], 
            **bcquery.orm_to_dict(row)
        )
        name = re.sub(r'\W+', '_', member_data['climber_name']).lower()
        permits.append((
            member_id, 
            f'special_use_permit_{name}_{member_id}.pdf',
            fill_permit(member_data)
        ))
        climber_ids.add(row.climber_id)

    if len(permits) == 0:
        expedition_member_id_string = ', '.join(expedition_member_ids)
        raise RuntimeError(
            'PDFs could not be created because no expediton_member_ids' 
            ' matched ' + expedition_member_id_string
        )
    
    as_zip = export_type != 'merged' and len(permits) > 1
    ext = '.zip' if as_zip else '.pdf'
    display_name = (
        permits[0][1] if len(permits) == 1
        else f'special_use_permit_{expedition_id}_{re.sub(r"\W+", "_", expedition_name)}{ext}'
    )
    token, out_path = create_export_record(
        ext, 
        display_name, 
        True,
        entities={'climbers': climber_ids}
    )

    if len(permits) == 1:
        with open(out_path, 'wb') as f:
            f.write(permits[0][2])
    elif export_type == 'merged':
        writer = PdfWriter()
        for i, (_, _, pdf) in enumerate(permits):
            reader = PdfReader(BytesIO(pdf))
            reader.add_form_topname(f'p{i}')   # unique field names per permit
            writer.append(reader)
        with open(out_path, 'wb') as f:
            writer.write(f)
    else:
        with ZipFile(out_path, 'w', ZIP_DEFLATED) as z:
            for _, filename, pdf in permits:
                z.writestr(filename, pdf)

    return jsonify({'missing_country': climbers_missing_country,
                    'path': f'/flask/files/{token}'})


# Default excel query exporter
def write_query_to_excel(
        query_data, 
        excel_path, 
        template_buffer=BytesIO(),
        excel_start_row=0, 
        write_columns=True, 
        write_mode='a',
        query_url=''
    ):

    # Write to an in-memory BytesIO buffer
    if_sheet_exists = 'overlay' if write_mode == 'a' else None
    with ExcelWriter(template_buffer, engine='openpyxl', mode=write_mode, if_sheet_exists=if_sheet_exists) as writer:
        query_data.to_excel(writer, sheet_name='data', startrow=excel_start_row, header=write_columns, index=False)

        # Microsoft doesn't support URLs longer than 255 in the HYPERLINK function so 
        #	just don't include them at all
        # Add the query URL as a hyperlink
        # if query_url and len(query_url) < 255:
        # 	workbook = writer.book
        # 	# Note that the below code is valid for the openpyxl engine
        # 	sheet = workbook.create_sheet('Query URL')
        # 	sheet['A1'] = f'=HYPERLINK("{query_url}", "Click to open query")'

    # Write the buffer to disk
    with open(excel_path, 'wb') as f:
        f.write(template_buffer.getvalue())


# Handle guide_company_client_status and guide_company_briefings queries
def write_guided_company_query_to_excel(client_status, briefings, excel_path, title_text, query_url, template_buffer):

    # write to an in-memory BytesIO buffer
    with ExcelWriter(template_buffer, engine='openpyxl', mode='a', if_sheet_exists='overlay') as writer:
        workbook = writer.book #openpyxl Workbook

        if len(client_status):
            client_status.to_excel(writer, sheet_name='Client Status', startrow=2, header=False, index=False)
            workbook['Client Status']['A1'] = title_text
        else:
            workbook.remove(workbook['Client Status'])

        if len(briefings):
            briefings.to_excel(writer, sheet_name='Briefings', startrow=1, header=False, index=False)

        # Microsoft doesn't support URLs longer than 255 in the HYPERLINK function so 
        #	just don't include them at all
        # if query_url and len(query_url) < 255:
        # 	sheet = workbook.create_sheet('Query URL')
        # 	sheet['A1'] = f'=HYPERLINK("{query_url}", "Click to open query")'

    # Write the buffer to disk
    with open(excel_path, 'wb') as f:
        f.write(template_buffer.getvalue())


# Export results of predefined queries
@app.route('/flask/reports/export_query', methods=['POST'])
def export_query():
    
    data = dict(request.form)

    # Make sure any filename is unique
    random_string = get_random_string()

    query_name = data['query_name']

    # Convert JSON string arrays to lists because arrays can't be sent directly
    data['columns'] = json.loads(data['columns'])
    if query_name == 'guide_company_client_status' or query_name == 'guide_company_briefings':
        data['client_status_columns'] = json.loads(data['client_status_columns'])
        data['briefing_columns'] = json.loads(data['briefing_columns'])

    data['query_data'] = json.loads(data['query_data'])

    #TODO: consider re-writing so that temporary results get written when query is first run
    
    if data['export_type'] == 'excel':
        
        # Required args for create_export_record()
        ext = '.xlsx'
        display_filename =  (
            data['base_filename'] + ext 
            if 'base_filename' in data  
            else f'{query_name}_{random_string}{ext}'
        )
        
        excel_write_mode = 'w' # default to write a new file
        
        # If there's a template, load it in memory as a writeable buffer
        template_path = os.path.join(
            get_content_dir('assets'), f'{query_name}.xlsx'
        )
        template_bytes = b''
        if os.path.isfile(template_path):
            with open(template_path, 'rb') as f:       
                template_bytes = f.read()
            excel_write_mode = 'a' # keep template style, write in append mode
        template_buffer = BytesIO(template_bytes)

        if query_name == 'guide_company_client_status' or query_name == 'guide_company_briefings':
            query_data = data['query_data']

            # Check which PII records are included (only status data has it)
            client_status = query_data['client_status']
            entity_ids = auditor.inspect_rows(client_status, 'sql')

            client_status = DataFrame(client_status).reindex(columns=data['client_status_columns'])
            briefings = DataFrame(query_data['briefings']).reindex(columns=data['briefing_columns'])
            
            # Store writer function to call later once we have server filename
            writer = lambda path: write_guided_company_query_to_excel(
                client_status, 
                briefings, 
                path,
                data['title_text'],
                data['query_url'],
                template_buffer
            )
        else:
            # Check which PII records are included
            query_data = data['query_data']
            entity_ids = auditor.inspect_rows(query_data, 'sql')

            query_data = DataFrame(query_data).reindex(columns=data['columns'])

            # Store writer function to call later once we have server filename
            writer = lambda path: write_query_to_excel(
                query_data, 
                path, 
                template_buffer=template_buffer,
                excel_start_row=int(data.get('excel_start_row') or 0),
                write_columns=data['excel_write_columns'],
                query_url=data.get('query_url') or '',
                write_mode=excel_write_mode,
            )

    else:
        template_name = f'{query_name}.html'
        if not os.path.isfile(os.path.join(os.path.dirname(__file__), 'templates', template_name)):
            template_name = 'export_query.html'
            
        if query_name == 'guide_company_client_status':
            # Check which PII records are included
            entity_ids = auditor.inspect_rows(
                data['query_data']['client_status'],
                'sql'
            )
            data['briefing_title_text'] = data['title_text'].replace('Client Status', 'Scheduled Briefings')
        else:
             entity_ids = auditor.inspect_rows(data['query_data'], 'sql')

        # Store writer function to call later once we have the server filename
        html = render_template(template_name, **data) 

        # render html
        wait_for_weasyprint()
        html = weasyprint.HTML(string=html)

        # write to disk
        ext = '.pdf'
        display_filename = f'{query_name}{ext}'

        writer = html.write_pdf

    # Each branch of the control flow defines ext, display_filename, 
    #   entity_ids, and writer (a callable function to write the file) 
    # Entity IDs are a list of (entity, id) tuples, but register_file() needs a 
    #   dictionary of {entity: [id1, id2...]}
    entities = {}
    for entity, id_ in entity_ids:
        if entity not in entities:
            entities[entity] = []
        entities[entity].append(id_)
    # Register the file
    token, server_filename = create_export_record(
        ext, 
        display_filename, 
        bool(entity_ids),
        entities=entities
    )
    # call the writer function to write the file to disk
    writer(server_filename)
    
    return f'flask/files/{token}'

#--------------- Reports ---------------------#


#---------------- DB I/O ---------------------#

# All-purpose SELECT query endpoint
@app.route('/flask/db/select', methods=['POST'])
def run_select_query():
    request_data = request.get_json()	
    response_data = bcquery.query_db(request_data)
    request_id = str(uuid4())
    auditor.record_rows(
        response_data, 
        select_source(request_data), 
        request_id=request_id
    )
    response = {
        'data': response_data,
        'audit_request_id': request_id
    }

    if 'queryTime' in request_data:
        response['queryTime'] = request_data['queryTime']

    return jsonify(response)


@app.route('/flask/db/select/rangers', methods=['POST'])
def query_rangers():

    with ReadSession() as session:
        users = TABLES.users
        stmt = (
            select(
                users.id,
                (users.first_name + ' ' + users.last_name).label('full_name')
            ).where(
                users.user_role_code == 2, # rangers
                users.user_status_code == 2 # enabled
            ).order_by('full_name')
        )
        result = session.execute(stmt)
        response = {'data': bcquery.select_result_to_dict(result)}

        return jsonify(response)


@app.route('/flask/db/select/climbers', methods=['POST'])
def query_climbers():

    request_data = request.get_json()
    climber_id = request_data.get('climber_id')
    
    # If a climber_id was given, just return the climber
    if climber_id:
        with ReadSession() as session:
            climbers = TABLES['climber_info_view']
            row = session.get(climbers, climber_id)
            # If a single ID was invalid, ROLLBACK the entire transaction
            if not row:
                raise RuntimeError(f'No climber with ID {climber_id} found')
            return jsonify({
                'data': [bcquery.orm_to_dict(row)]
            })

    search_string = request_data.get('search_string')
    is_guide = request_data.get('is_guide')
    is_7_day = request_data.get('is_7_day')
    query_all_fields = request_data.get('query_all_fields')

    where_clause = ''
    if is_7_day:
        where_clause += f' WHERE {schema}.climber_info_view.id IN (SELECT climber_id FROM {schema}.seven_day_rule_view)'
    if is_guide:
        where_clause += ' AND is_guide' if where_clause else ' WHERE is_guide'


    # for the climbers page, results are paginated and only n_records climbers 
    #	are returned at a time. If this option is specified, get records from 
    #	min_index to min_index + n_records, as numbered in alphabetical order 
    #	by name
    min_index = int(request_data.get('min_index') or 1)
    n_records = int(request_data.get('n_records') or 0)
    index_where = ''
    if n_records:
        index_where = f'WHERE row_number BETWEEN :min_index AND :max_index'

    sql = ''
    if search_string:
        core_sql = f'''
            SELECT
                *	
            FROM (
                SELECT 
                    id, 
                    min(sort_order) AS first_sort_order
                FROM (
                    WITH climber_names AS (
                        SELECT 
                            *,
                            regexp_replace(first_name, '\\W', '', 'g') AS re_first_name, 
                            regexp_replace(middle_name, '\\W', '', 'g') AS re_middle_name, 
                            regexp_replace(last_name, '\\W', '', 'g') AS re_last_name,
                            regexp_replace(full_name, '\\W', '', 'g') AS re_full_name,
                            email_address AS email
                        FROM {schema}.climber_info_view
                    )
                    SELECT *, 1 AS sort_order FROM climber_names WHERE 
                        re_first_name ILIKE :search_string || '%%' 
                    UNION ALL 
                    SELECT *, 2 AS sort_order FROM climber_names WHERE 
                        re_first_name || re_middle_name ILIKE :search_string || '%%' AND
                        re_first_name NOT ILIKE :search_string || '%%'
                    UNION ALL 
                    SELECT *, 3 AS sort_order FROM climber_names WHERE 
                        re_first_name || re_last_name ILIKE :search_string || '%%' AND
                        (
                            re_first_name NOT ILIKE :search_string || '%%' OR
                            re_first_name || re_middle_name NOT ILIKE :search_string || '%%'
                        )
                    UNION ALL
                    SELECT *, 4 AS sort_order FROM climber_names WHERE 
                        re_last_name ILIKE :search_string || '%%' AND
                        (
                            re_first_name NOT ILIKE :search_string || '%%' OR
                            re_first_name || re_middle_name NOT ILIKE :search_string || '%%' OR
                            re_first_name || re_last_name NOT ILIKE :search_string || '%%'
                        )
                    UNION ALL 
                    SELECT *, 5 AS sort_order FROM climber_names WHERE 
                        re_middle_name || re_last_name ILIKE :search_string || '%%' AND 
                        re_middle_name IS NOT NULL AND 
                        (
                            re_first_name NOT ILIKE :search_string || '%%' OR
                            re_first_name || re_middle_name NOT ILIKE :search_string || '%%' OR
                            re_first_name || re_last_name NOT ILIKE :search_string || '%%' OR 
                            re_last_name NOT ILIKE :search_string || '%%'
                        )
                    UNION ALL
                    SELECT *, 6 AS sort_order FROM climber_names WHERE 
                        similarity(re_full_name, :search_string) > 0.5 AND 
                        (
                            re_first_name NOT ILIKE :search_string || '%%' OR
                            re_first_name || re_middle_name NOT ILIKE :search_string || '%%' OR
                            re_first_name || re_last_name NOT ILIKE :search_string || '%%' OR 
                            re_last_name NOT ILIKE :search_string || '%%' OR
                            re_middle_name || re_last_name NOT ILIKE :search_string || '%%'
                        )
                    UNION ALL
                    SELECT *, 7 AS sort_order FROM climber_names WHERE 
                        similarity(lower(email), lower(:email_search_string)) > 0.5 AND 
                        (
                            re_first_name NOT ILIKE :search_string || '%%' OR
                            re_first_name || re_middle_name NOT ILIKE :search_string || '%%' OR
                            re_first_name || re_last_name NOT ILIKE :search_string || '%%' OR 
                            re_last_name NOT ILIKE :search_string || '%%' OR
                            re_middle_name || re_last_name NOT ILIKE :search_string || '%%' OR 
                            similarity(re_full_name, :search_string || '%%') <= 0.5
                        )
                ) t 
                GROUP BY full_name, id
            ) gb 
            JOIN {schema}.climber_info_view ON gb.id = climber_info_view.id 
            {where_clause}
            ORDER BY first_sort_order::text || full_name
        '''

    else:
        core_sql = f'''
            SELECT 
                *  
            FROM {schema}.climber_info_view 
            {where_clause}
        '''

    # If n_records given, execute the core sql as a subquery and return
    #	n_records starting with the specified min_index
    if n_records:
        sql = f''' 
            SELECT * FROM (
                SELECT
                    row_number() over(),
                    *	
                FROM 
                    ( {core_sql} ) t1
            ) t2
            {index_where}
            ORDER BY row_number

        '''
    else:
        sql = core_sql

    return_count = request_data.get('return_count')
    with ReadSession() as session:
        params = {
            'search_string': re.sub(r'\W', '', search_string),
            'email_search_string': search_string, # don't remove special characters for email
            'is_guide': is_guide,
            'is_7_day': is_7_day,
            'min_index': min_index,
            'max_index': (min_index + n_records - 1) if n_records else '' 
        }
        result = session.execute(sqlatext(sql), params)
        response = {
            'data': bcquery.select_result_to_dict(result),
            'queryTime': request_data.get('queryTime')
        }
        if return_count:
            cursor = session.execute(sqlatext(f'SELECT count(*) FROM ({core_sql}) _'), params)
            response['count'] = cursor.first().count
        
        return jsonify(response)


@app.route('/flask/db/select/expeditions', methods=['POST'])
def query_expeditions():

    request_data = request.get_json()

    search_string = request_data.get('search_string')
    where_clauses = request_data.get('where') or []
    search_start_date = request_data.get('search_start_date')
    #expedition_name_in_where = len(list(filter(lambda x: x.get('column_name') == 'expedition_name', where_clauses)))
    if where_clauses:
        where_clauses = [
            bcquery.get_where_clause(
                TABLES,
                'expedition_info_view',
                where.get('column_name'), 
                where.get('operator') or '', 
                where.get('comparand')
            ) 
            for where in where_clauses
        ]

    view = TABLES['expedition_info_view']
    if search_start_date:
        where_clauses.append(
            sqlafunc.coalesce(view.planned_departure_date, view.actual_departure_date) >= search_start_date
        )

    
    similarity_select = []
    order_by = [asc(view.expedition_name)]
    if search_string:# and not expedition_name_in_where:
        # define the similarity() epxression for reuse 
        similarity = sqlafunc.similarity(
            sqlafunc.lower(view.expedition_name), 
            search_string.lower()
        )
        # CASE statement used for ORDER BY and as a SELECTed column
        similarity_case = case(
            # boost expeditions that start with search string by adding 1 to the similarity score
            (view.expedition_name.ilike(f'{search_string}%'), 1 + similarity),
            else_=similarity
        ).label('search_score')
        order_by = [desc(similarity_case), asc(view.expedition_name)]
        # Only select expeditions where the similarity() score is greater than 0.3 (similarity() returns 
        #	scores between 0 and 1 where 1 is the best match)
        where_clauses.append(similarity_case > 0.3)
        
        # The similarity SELECT column needs to be wrapped in a list so in case we never entered this 'if'
        #	block, the destructuring *[] idiom can be silently ignored. If we did get here, the list will
        #	be unpacked and the similar CASE clause will be added to the SELECTed columns
        similarity_select = [similarity_case]

    statement = select(
            view.expedition_id,
            view.expedition_name,
            view.backcountry_expedition_name,
            view.group_status_code,
            *similarity_select
        ).where(
            *where_clauses
        ).order_by(
            *order_by
        ).distinct()

    with ReadSession() as session: 
        result = session.execute(statement)

        return jsonify({
            'data': bcquery.select_result_to_dict(result),
            'queryTime': request_data.get('queryTime')
        })


def save_db_edits(request_data):
    """
    Process INSERT and UPDATE requests. The INSERT data come in as 
    {
        root_table: [
            {
                root_data_1: {
                    values: {...}, 
                    children: {
                        child_table: [
                            {
                                values: {...},
                                child_table_1: {...}
                            ...

    UPDATE data come in as 
    {
        table_1: [
            {field_1: value_1, field_2: value_2},
            {field_1: value_1, field_2: value_2}
            ...
        ],
        table_2: [
            ...
        ]
    }
    """
    foreign_columns = request_data.get('foreign_columns') or {}
    year = request_data.get('year')

    # For inserts, map the HTML element IDs to database IDs
    inserted_rows = {}
    
    # For collecting filenames from INSERTS to save files later
    attachments = {}

    # Permit number won't increment with each expedition member since we insert all of 
    #	the data at once. Get the permit number independent of the transaction and
    #	manually increment it. Note that permit_number is defined outside of walk_inserts()
    #	but is modified within it
    permit_number = int(get_next_permit_number(year))

    # Helper function to recursively create inserts
    def walk_inserts(data, parent_row, session):
        # data should be dictionary with items as {table_name: [values]}
        for table_name, table_data_list in data.items():
            
            # Get the ORM class factory
            table = TABLES[table_name]
            
            # Loop through each list item, which is a dictionary of {field: value}
            for table_data in table_data_list:
                html_id = table_data.get('html_id')
                
                values = table_data.get('values')
                if not values:
                    continue
                
                if table_name == 'expedition_members' and not 'permit_number' in values:
                    if not year:
                        raise ValueError('Year not specified in request data but permit number was not in insert data')
                    # Declare that we're using the permit_number var from the parent scope
                    nonlocal permit_number
                    values['permit_number'] = f'TKA-{str(year)[-2:]}-{permit_number}'
                    permit_number += 1 # manually increment
                
                if table_name == 'attachments':
                    filename = values.get('client_filename')
                    if not filename:
                        raise ValueError(f'Filename not specified in request data for #{html_id}')
                    attachments[filename] = html_id

                # Create the row
                child_row = table(**values)
                
                # Add to the parent, which will relate the records by the appropriate IDs
                #	The automapped class factory automatically creates the relationship, 
                #	naming it <child_table_name>_collection
                getattr(parent_row, f'{table_name}_collection')\
                    .append(child_row)

                # For now, just map the ID to ORM class instance. Once the data are inserted,
                #	the database ID will automatically be set
                inserted_rows[html_id] = child_row

                # recurse through the tree
                walk_inserts(table_data.get('children') or {}, child_row, session)


    with WriteSession() as session, session.begin():

        # Loop through each parent table at the root of the inserts dicitionary
        #	and iterate successively through each child record
        inserts = request_data.get('inserts') or {}
        for root_table_name, root_data_list in inserts.items():
            for root_data in root_data_list:
                root_table = TABLES[root_table_name]
                values = root_data.get('values')
                root_id = root_data.get('id')
                # If there were values defined in the insert dict, 
                #	this is a new record that needs to be inserted
                if values:
                    root_row = root_table(**values)
                    session.add(root_row) # add as an INSERT
                    html_id = root_data.get('html_id')
                    if html_id:
                        inserted_rows[html_id] = root_row

                # If there's an 'id' property, the parent already exists
                elif root_id:
                    root_row = session.get(root_table, root_id)
                else:
                    raise RuntimeError(f'No "values" or "id" in request for table "{root_table_name}"')

                children = root_data.get('children') or {}

                walk_inserts(children, root_row, session)

        # If files were sent in the request but no attachment information was, raise
        if len(attachments) == 0 and request.files:
            raise RuntimeError('A file was sent to server but there was no attachment information')
        
        # Save attachments to server
        for filename, html_id in attachments.items():
            # Save the file
            token, file_path = save_attachment_to_file(filename, request.files.get(filename))

            # Set the value of the ORM attachment 
            row = inserted_rows[html_id]
            row.token = token
            row.file_path = file_path

        # Save an updates to existing records
        updates = request_data.get('updates') or {}
        for table_name, update_data_dict in updates.items():
            table = TABLES[table_name]
            for update_id, update_data in update_data_dict.items():
                session.query(table).where(table.id == update_id)\
                    .update(update_data)

        # Send the changes to the DB. To get the foreign keys in the next *for* 
        #	block, the data have to be flushed. The IDs also have to be retrieved 
        # 	within the with/as block because the session has to still be active 
        session.flush()

        # Get the table name, HTML element ID, database ID, and foreign keys as a 
        #	dictionary for each INSERTed row
        html_ids = []
        for html_id, row in inserted_rows.items():
            table_name = row.__class__.__table__.name
            foreign_keys = {
                d['foreignTable']: getattr(row, d['column']) 
                for d 
                in foreign_columns.get(row.__class__.__table__.name) or []
            }
            html_ids.append({
                'table_name': table_name, 
                'html_id': html_id, 
                'db_id': row.id,
                'foreign_keys': foreign_keys
            })

        session.commit()
        
    
    return {'data': html_ids}


@app.route('/flask/db/save', methods=['POST'])
def save_from_client():
    """
    save data from client
    """
    request_data = json.loads(request.form['data'])
    return save_db_edits(request_data)


@app.route('/flask/db/save/config', methods=['POST'])
def save_config():
    """
    Endpoint to save config and CUA company data. This needs a sepearate enpoint 
    because inserts to the cua_company_codes table need to be checked for 2 things: 
        1) that the company name doesn't already exist in the 'name' column 
            of the table. This could happen, in part, because when a user 
            'deletes' a row, it actually just gets disabled by setting the 
            sort_order to null. In that case the CUA company just needs to 
            be re-enabled 
        2) for actual new inserts, the code value needs to be generated by
            getting the current max code value
    Additionally, the sort_order for all rows needs to be updated so the options 
    can be queried in alphabetical order
    """
    request_data = request.get_json()

    # for CUA inserts, make sure the name isn't a duplicate. 
    cua_inserts = request_data.get('cua_inserts') or []
    cua_updates = request_data.get('cua_updates') or {}
    inserts = {'cua_company_codes': []}
    
    codes = TABLES['cua_company_codes']
    with ReadSession() as session:
        result = [
            bcquery.orm_to_dict(row) 
            for row  
            in session.query(codes)
                .where(codes.name != 'None') # exclude from sort_order update
        ]
    
    sort_order_update = {} # for inserts, use this dict to relate DB IDs, html IDs, and codes
    enabled_updates = [] # for adding to save_result so re-enabled rows have data-table-id
    if len(cua_inserts):
        max_sort_order = max(*[row['sort_order'] or -1 for row in result])
        max_code = max(*[row['code'] for row in result])
        for ii, insert_info in enumerate(cua_inserts):
            name = insert_info['name']
            is_update = False
            # Check if the name already exists in the database. If it does, the sort_order
            #	must be null. Set it to something so that when sort_order is updated for the
            #	whole table later, it will include 
            for ir, row in enumerate(result):
                if row['name'] == name:
                    max_sort_order += 1;
                    # Add to updates (and include name for sorting later even though it's 
                    #	pointless for the actual UPDATE query)
                    cua_updates[row['id']] = {'name': name, 'sort_order': max_sort_order}
                    # and remove from inserts since it's actually an update
                    disabled_insert = cua_inserts.pop(ii)
                    disabled_insert['db_id'] = row['id']
                    disabled_insert['code'] = row['code']
                    enabled_updates.append(disabled_insert)

                    # Set the sort order on this row so it will be inlcuded in the bulk 
                    #	sort_order update later
                    result[ir]['sort_order'] = max_sort_order
                    is_update = True
                    break
            # Otherwise, the new name needs to actually be inserted
            if not is_update:
                max_code += 1;
                html_id = insert_info['html_id']
                values = {'name': name, 'code': max_code}
                inserts['cua_company_codes'].append(
                    {
                        'values': values,
                        'html_id': html_id
                    }
                )
                # save_db_edits() will return a dictionary for each insert with the
                #	HTML ID and the database ID. To tie the name to the DB ID, 
                #	populate a dict with HTML ID as a key and name as the value
                sort_order_update[html_id] = values

    updates = {
        'cua_company_codes': cua_updates, 
        'config': request_data.get('config_updates') or {}
    }
    
    # TODO: when re-enabling an existing but disabled row, save_result doesn't return the code as it does for actual inserts
    save_result = save_db_edits({'inserts': inserts, 'updates': updates})

    # Update sort order
    names = {}
    # First get names for existing rows
    for row in result:
        # If the sort order isn't set, 
        if row['sort_order'] == None:
            continue

        row_id = row['id']
        # If the name is being updated, add the updated name, not the name from the DB
        if row_id in cua_updates:
            names[cua_updates[row_id]['name']] = row_id
        else:
            names[row['name']] = row_id
    # Then get names from inserts. Also, the save_result has html_id: db_id pairs, but we actually 
    #	need to return the code value, not the DB ID, so swap out the ID for the code
    response = {'data': []}
    for insert_id in save_result['data']:
        html_id = insert_id['html_id']
        row_name = sort_order_update[html_id]['name']
        names[row_name] = insert_id['db_id']
        response['data'].append({'html_id': html_id, 'code': sort_order_update[html_id]['code']})

    # re-enabled rows were already added to names when looping through the results list
    #	but they need to be added to the response so the code can be set as the data-table-id
    for update in enabled_updates:
        # html_id = update['html_id']
        # row_name = update['name']
        # names[row_name] = update['db_id']
        response['data'].append({'html_id': update['html_id'], 'code': update['code']})

    with WriteSession() as session, session.begin():
        current_sort_order = 2 # start at 2 because sort_order for 'None' is always 1
        # Loop through the names in sorted order and update the sort_order incrementally
        for sorted_name in sorted(names.keys(), key=str.casefold): #str.casefold to ignore case
            row_id = names[sorted_name]
            row = session.get(codes, row_id)
            row.sort_order = current_sort_order
            session.flush()
            current_sort_order += 1
        
        session.commit()

    return response


def delete_from_table(session:Session, table_name:str, id_list:[int], returning:dict={}) -> dict: 
    
    # For collecting values that would be in RETURNING clauses.
    #	The dict is in the form { table_name: [{column: value}] }
    returned = {}

    table = TABLES.get(table_name)
    if not table:
        raise ValueError(f'The table "{table_name}" does not exist')

    for table_id in id_list:
        # Get the row by ID
        row = session.get(table, table_id)	
        # If a single ID was invalid, ROLLBACK the entire transaction
        if not row:
            raise RuntimeError(f'No {table_name} row with ID {table_id} found')
        
        if returning:
            if not table_name in returned:
                returned[table_name] = []
            returned[table_name].append(
                 {
                     column_name: bcquery.sanitize_query_value(getattr(row, column_name)) 
                     for column_name in returning[table_name]
                 } 
            )
        session.delete(row)

    return returned


@app.route('/flask/db/delete/by_id', methods=['POST'])
def delete_by_id():

    request_data = request.get_json()

    table_name = request_data.get('table_name')
    if not table_name:
        raise ValueError('table_name not specified in request data')

    ids = request_data.get('db_ids')
    if not ids:
        raise ValueError('"db_ids" not specified in request data')
    try:
        id_list = (
            # If it's a list, make sure they're all integers
            [int(i) for i in ids] 
            if isinstance(ids, list)
            else [int(ids)] # otherwise, just make it a list of length 1
        )
    except ValueError:
        raise ValueError('Invalid ID in id_list: ' + str(ids))

    returning = request_data.get('returning')

    # Execute deletes within a transaction so an error will ROLLBACK 
    #	any would-be successful deletes
    with WriteSession() as session, session.begin():
            returned = delete_from_table(session, table_name, id_list, returning)

    return jsonify({
        'data': returned
    })


@app.route('/flask/db/delete/from_multiple_tables', methods=['POST'])
def delete_from_mutliple_tables():
    request_data = request.get_json()

    if not isinstance(request_data, dict):
        raise ValueError('Invalid request_data: ' + str(request_data))

    returning = request_data.get('returning') or {}

    returned = {}
    # Execute deletes within a transaction so an error will ROLLBACK 
    #	any would-be successful deletes
    with WriteSession() as session, session.begin():
        for table_name, id_list in request_data.items():
            if table_name not in TABLES:
                raise ValueError(f'"{table_name}" not a valid table name')
            if not isinstance(id_list, list):
                raise ValueError(f'invalid ID list for table {table_name}: {str(id_list)}')
            # make sure all IDs are integers
            try:
                id_list = [int(id_) for id_ in id_list]
            except:
                raise ValueError(f'invalid ID for table {table_name}: {str(id_list)}')
            if len(id_list) == 0:
                continue
            returned |= delete_from_table(session, table_name, id_list, returning)

    return jsonify({
        'data': returned
    })


def get_next_permit_number(year: int) -> str:
    """
    Generate the next permit number for a given year.

    @param: year - year to generate the permit for. Permits are numbered sequentially 
        within a year
    """
    sql = sqlatext(f'''
        SELECT 
        max(substring(m.permit_number, '\\d+$')::INTEGER) AS max_permit  
        FROM {schema}.expedition_members m
        JOIN {schema}.expeditions e ON m.expedition_id=e.id
        WHERE 
            extract(year FROM coalesce(planned_departure_date, actual_departure_date))=:full_year AND
            m.permit_number LIKE :permit_search_str
    ''')
    with ReadSession() as session:
        cursor = session.execute(sql, {'full_year': year, 'permit_search_str': f'TKA-{str(year)[-2:]}-%'})
        row = cursor.first()
        if row:
            # Permit format: TKA-YY-####. Just return just the number + 1
            return str((row.max_permit or 0) + 1)
        else:
            raise RuntimeError('Failed to get next permit number')


@app.route('/flask/next_permit_number', methods=['POST'])
def request_next_permit_number():
    
    data = request.form
    if not 'year' in data:
        raise KeyError('Year not given in request data')
    else:
        year = int(data['year'])

    return get_next_permit_number()




def save_attachment_to_file(
        client_filename: str, 
        uploaded_file: FileStorage | None = None,
        contains_pii: bool = True
    ) -> str:
    """
    Save a file passed to the server
    """
    client_basename, extension = os.path.splitext(client_filename)
    server_filename = str(uuid4()) + extension	
    
    # Add file to audit manifest
    token, server_filename = auditor.register_file(
        client_filename,
        extension,
        contains_pii,
        file_type='attachment',
        ttl_hours=None #never expires
    )

    # Save file using secure token filename
    file_path = os.path.join(get_content_dir('attachments'), server_filename)
    (uploaded_file or request.files[client_filename]).save(file_path)

    return token, file_path


@app.route('/flask/attachments/add_expedition_member_files', methods=['POST'])
def save_attachment():
    
    attachment_data = json.loads(request.form['attachment_data'])
    #engine = dbutils.get_engine()
    failed_files = []
    attachment_ids = [] # return to set UI element .data() attributes
    with write_engine.connect() as conn:
        for filename, data in attachment_data.items():
            try:
                client_filename = data['client_filename']
                client_basename, extension = os.path.splitext(client_filename)
                server_filename = str(uuid4()) + extension	
                file_path = os.path.join(get_content_dir('attachments'), server_filename)
                data['file_path'] = os.path.abspath(file_path)
                request.files[client_filename].save(file_path)
                sorted_columns = sorted(data.keys())
                sql = f'''
                    INSERT INTO {schema}.attachments ({','.join(sorted_columns)}) 
                    VALUES ({','.join([':' + k for k in sorted_columns])})
                    RETURNING id
                '''
                cursor = conn.execute(sqlatext(sql), data)
                result = cursor.first()
                attachment_ids.append({
                    'id': result.id, 
                    'expedition_member_id': data['expedition_member_id']
                })
            except Exception as e:
                failed_files.append({
                    'filename': client_filename,
                    'error': str(e),
                    'attachment_data': data
                })

    return {'failed_files': failed_files, 'attachment_ids': attachment_ids}


@app.route('/flask/attachments/delete_expedition_member_file', methods=['POST'])
def delete_attachment():
    filename = os.path.basename(request.form['file_path'])
    file_path = os.path.join(get_content_dir('attachments'), filename)
    if (os.path.isfile(file_path)):
        os.remove(file_path) # requires modify permissions for server AD user
        return 'true'
    else:
        return 'false'


@app.route('/flask/merge_climbers', methods=['POST'])
def merge_climbers():
    """
    Transfer all expedition_member records from one climber profile to another. There are many 
    duplicate climber records for the same person, so this endponit allows users to merge them 
    by replacing the climber_id of expedition_members records for one climber with another.
    The climber record that no longer has any associated expedition_member records can then 
    be safely deleted

    Request parameters:
    selected_climber_id - the numeric ID of the climber record that the user intends to maintain
    merge_climber_id - the numeric ID of the climber record that the user intends to merge with 
        the maintained climber record

    """
    data = dict(request.form)
    
    if not 'selected_climber_id' in data:
        raise ValueError('selected_climber_id was not specified')
    if not 'merge_climber_id' in data:
        raise ValueError('selected_climber_id was not specified')
    
    engine = dbutils.get_engine()
    with write_engine.connect() as conn:
        # First, update the expedition_member records for the climber to merge. To prevent duplicate 
        #	expedition member entries when someone tries to merge two climbers that are on at least
        #	one expedition together, filter out expeditions they both belong to. In practice, this 
        # 	shouldn't ever be the case but it is possible
        update_result = conn.execute(
            sqlatext(f'''
                UPDATE {schema}.expedition_members 
                SET climber_id=:selected_climber_id 
                WHERE 
                    climber_id=:merge_climber_id AND 
                    expedition_id NOT IN (
                        SELECT expedition_id FROM {schema}.expedition_members WHERE climber_id=:selected_climber_id
                    )
                RETURNING id'''),
            data
        )
        # expedition_member records have now been transferred so the climber record to merge
        #	can now be safely deleted
        delete_result = conn.execute(
            sqlatext(f'''DELETE FROM {schema}.climbers WHERE id=:merge_climber_id RETURNING id'''),
            data
        )

        return {'update_result': [r._asdict() for r in update_result.fetchall()]}

#---------------- DB I/O ---------------------#


if __name__ == '__main__':

    app.run()#debug=True)
