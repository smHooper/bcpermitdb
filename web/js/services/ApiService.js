/*
All communication with the Flask backend. Methods return jQuery jqXHR objects, which are
thenables, so callers can use either .done()/.fail() or async/await
*/
export class ApiService {
    constructor({ modal, config }) {
        this.modal = modal;   // to show error dialogs
        this.config = config; // for the DB admin's email address in error messages
    }

    /* ---- Thin HTTP wrappers ---- */

    get(url, options = {}) {
        return $.get({ url, ...options });
    }

    post(url, options = {}) {
        return $.post({ url, ...options });
    }

    /* POST a JSON body */
    postJSON(url, body) {
        return $.post({
            url,
            data: JSON.stringify(body),
            contentType: 'application/json'
        });
    }

    /* Escape hatch for requests that need full $.ajax options */
    ajax(options) {
        return $.ajax(options);
    }

    /* ---- Database ---- */

    /*
    Run a SELECT query by sending either structured parameters (tables/selects/joins/where/orderBy)
    to the SQLAlchemy ORM, or raw parameterized SQL
    */
    queryDB({ 
            tables = [], 
            selects = {}, 
            joins = [], 
            where = {}, 
            orderBy = [], 
            sql = '', 
            sqlParameters = {}, 
            returnTimestamp = false 
        } = {}) {
        // Structured request if any selects/where/tables were given, otherwise raw SQL
        const requestData = Object.keys({ ...selects, ...where }).length || tables.length ?
            { tables, select: selects, joins, where, order_by: orderBy } :
            { sql, params: sqlParameters };

        if (returnTimestamp) requestData.queryTime = (new Date()).getTime();

        return this.postJSON('/flask/db/select', requestData);
    }

    /* Delete one or more rows by ID. `id` is a single ID or an array of IDs */
    deleteByID(tableName, id, { returning = {} } = {}) {
        const requestData = { table_name: tableName, db_ids: id };
        if (Object.keys(returning).length) requestData.returning = returning;

        return this.postJSON('/flask/db/delete/by_id', requestData);
    }

    /*
    Delete rows by ID from several tables
    @param deleteIDs - {tableName: [id1, id2]}
    @param returning - optional {tableName: [column1, column2]} columns to return
    */
    deleteFromMultipleTables(deleteIDs, { returning = {} } = {}) {
        const requestData = { ...deleteIDs };
        if (Object.keys(returning).length) requestData.returning = returning;

        return this.postJSON('/flask/db/delete/from_multiple_tables', requestData);
    }

    /* ---- Error handling ---- */

    getDBContactMessage() {
        const adminEmail = this.config.get('db_admin_email');
        const contactText = 'Contact your database administrator';
        const contactStr = adminEmail ? 
            // Make it an email link
            `<a href="mailto:${adminEmail}">${contactText}</a>` :
            // Otherwise make it dumb text
            contactText;

        return ' Make sure you\'re still connected to the NPS network and' +
            ` try again. ${contactStr} if the problem persists.`;
    }

    /*
    Check whether a response is a Python server error. Returns the exception text if so
    (truthy) or false if not. If errorExplanation is given, also shows an error modal
    */
    pythonReturnedError(resultString, { errorExplanation = '' } = {}) {
        resultString = String(resultString); // the response might be an object
        if (!resultString.startsWith('ERROR: Internal Server Error')) return false;

        // Most Python exceptions are named *Error; fall back to something generic if not
        const pythonException = (
            resultString.match(/[A-Z]+[a-zA-Z]*Error: .*/) || ['unknown custom exception thrown']
        )[0].trim();

        if (errorExplanation !== '') {
            const messageBody = `
				${errorExplanation}${this.getDBContactMessage()}
				<div class="w-100 d-flex justify-content-between">
					<button
						role="button"
                        type="button"
						class="text-only-button pl-0"
						data-bs-toggle="collapse" 
                        data-bs-target=".modal-error-details-target" aria-expanded="false" aria-controls="modal-error-details-collapse"
					>
						Error details
					</button>
					<button
						role="button"
                        type="button"
						class="
                            text-only-button 
                            modal-error-details-target 
                            copy-error-text-button 
                            collapse
                        "
						data-bs-toggle="tooltip"
						data-placement="bottom"
					>
						Copy error text
					</button>
				</div>
				<p 
                    id="modal-error-details-collapse" 
                    class="
                        collapse 
                        modal-error-details-target 
                        modal-error-text-container 
                        pt-3
                    "
                >
					${resultString}
				</p>`;
            this.modal.show(messageBody, 'Unexpected Error');
        }

        return pythonException;
    }
}