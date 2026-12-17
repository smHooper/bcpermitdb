import { CONSTANTS, NON_EDITING_USER_ROLES } from '../constants.js';
import { parseURLQueryString } from '../utils/helpers.js';

/*
Who the user is, what they're allowed to do, and whether their login session is valid.
Contains no page-specific DOM work; the Page applies user info to the DOM
*/
export class AuthService {
    constructor({ api, config, modal }) {
        this.api = api;
        this.config = config;
        this.modal = modal;
        this.userInfo = {};  // filled by loadUserInfo()
        this.loginInfo = {}; // {username, expiration} persisted in localStorage
        config.loadValues(api); // load config values immediately so other services can use them
    }

    verifyPassword(clientPassword, username) {
        return this.api.postJSON(
            '/flask/check_password',
            { client_password: clientPassword, username }
        );
    }

    /* True once a user with a valid role and status was loaded */
    get isAuthorized() {
        return Boolean(this.userInfo.user_status_code && this.userInfo.user_role_code);
    }

    get isAdmin() {
        return Boolean(this.userInfo.isAdmin);
    }

    /* ---- Login session ---- */

    loadLoginInfo() {
        try {
            this.loginInfo = JSON.parse(window.localStorage.getItem('login') || '{}');
        } catch (err) {
            this.loginInfo = {}; // corrupt localStorage entry: treat as logged out
        }
    }

    sessionExpired(username) {
        return this.loginInfo.username !== username || this.loginInfo.expiration < new Date().getTime();
    }

    showSessionExpiredModal() {
        // After the user clicks OK, send them to the log-in page (and back here afterwards)
        const onShow = () => {
            $(`${this.modal.selector} .modal-button`).click(() => {
                window.location.href = `index.html?referer=${encodeURI(window.location.href)}`;
            });
        };
        const footerButtons = '<button class="generic-button modal-button close-modal" data-bs-dismiss="modal">OK</button>';
        this.modal.show('Your session has expired. Click OK to log in again.', 'Session Expired', {
            footerButtons,
            eventHandlerCallable: onShow,
            dismissable: false
        });
    }

    /* Expire the session now and go to the sign-in page */
    logout() {
        this.loginInfo.expiration = new Date().getTime();
        window.localStorage.login = JSON.stringify(this.loginInfo);
        window.location.href = 'index.html';
    }

    /* Ask the user to confirm before logging out (they'll lose unsaved data) */
    confirmLogout() {
        const onShow = () => {
            $(`${this.modal.selector} .confirm-button`).click(() => this.logout());
        };
        const footerButtons = `
			<button class="generic-button modal-button close-modal confirm-button" data-bs-dismiss="modal">Yes</button>
			<button class="generic-button secondary-button modal-button close-modal" data-bs-dismiss="modal">No</button>
		`;
        this.modal.show('Are you sure you want to log out? Any unsaved data will be lost', 'Log out?', {
            footerButtons,
            eventHandlerCallable: onShow
        });
    }

    /* ---- User info ---- */

    /*
    Fetch the current user's info. Resolves to the user info object, or null if the
    user has no account (an explanatory modal is shown in that case)
    */
    async loadUserInfo() {
        const urlParams = parseURLQueryString();
        const response = await this.api.ajax({
            url: 'flask/user_info',
            method: 'POST',
            // testClientSecret lets a test client impersonate a user
            data: urlParams.testClientSecret ? { client_secret: urlParams.testClientSecret } : {},
            cache: false
        });

        if (this.api.pythonReturnedError(response)) {
            throw new Error('User role query failed: ' + response);
        }
        const result = typeof response === 'object' ? response : JSON.parse(response);

        // No status/role means there's no user account for this Windows user
        if (!(result.user_status_code && result.user_role_code)) {
            // (config isn't loaded yet at this point in startup, so the admin email may be undefined)
            const programAdmin = await this.config.asyncGet('program_admin_email');
            const adminEmailLink = programAdmin ? `at <a href="mailto:${programAdmin}">${programAdmin}</a> ` : '';
            const message = `There is no user account for Windows user <strong>${result.ad_username}</strong>. Contact the backcountry permit program adminstrator ${adminEmailLink}if you have questions.`;
            this.modal.show(message, 'User Not Authorized', {
                footerButtons: '<a class="generic-button" href="index.html">OK</a>'
            });
            return null;
        }

        const { admin, superUser } = CONSTANTS.userRoleCodes;
        this.userInfo = {
            ...result,
            isAdmin: result.user_role_code == admin || result.user_role_code == superUser
        };
        return this.userInfo;
    }

    /* ---- Permissions ---- */

    /* Can the user edit data? (read-only role can't) */
    canEdit() {
        return !NON_EDITING_USER_ROLES.includes(this.userInfo.user_role_code);
    }

    /*
    For admin-only pages. Resolves if the user is an admin; otherwise shows a
    non-dismissable modal and rejects so the page stops loading
    */
    async requireAdmin() {
        if (this.isAdmin) return;

        const adminEmail = this.config.get('program_admin_email');
        const message = 'You do not have sufficient permissions to view this page. If you think this is an' +
            ` error, contact the program adminstrator at <a href="mailto:${adminEmail}">${adminEmail}</a>.`;
        const footerButtons = '<a href="dashboard.html" class="generic-button modal-button close-modal confirm-button">OK</a>';
        this.modal.show(message, 'Permission Error', { footerButtons, dismissable: false });
        throw new Error('Admin permissions required');
    }

    /*
    If the user can't edit, show a modal (and call onDismiss when it's closed so the page
    can switch to read-only mode). Returns whether editing is allowed
    */
    warnIfCannotEdit({ onDismiss = () => { } } = {}) {
        const allowEditing = this.canEdit();
        if (!allowEditing) {
            const onShow = () => {
                $(`${this.modal.selector} button.close-modal`).click(onDismiss);
            };
            const programAdmin = this.config.get('program_admin_email');
            const message = 'Your account does not have editing privileges. If you need edit privileges, contact' +
                ` the program adminstrator at <a href="mailto:${programAdmin}">${programAdmin}</a>`;
            this.modal.show(message, 'Editing Not Authorized', {
                modalType: 'alert',
                dismissable: false,
                eventHandlerCallable: onShow
            });
        }
        return allowEditing;
    }
}