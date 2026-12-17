import '../utils/extensions.js'; // jQuery plugins + Date.addDays
import { DUPLICATE_PAGE_NOTIFICATION_PATHS } from '../constants.js';
import { 
        CONSTANTS, 
        NON_EDITING_USER_ROLES, 
        ENTRY_META_FIELDS
    } from '../constants.js';

/*
Thin base class for every page. It owns the page LIFECYCLE only:
  1. bootstrap()  - app startup (environment, menu, user, session, table info, config)
  2. beforeInit() - optional subclass hook (e.g., admin check) that runs after bootstrap
  3. widgets()    - subclass lists the page's widgets; each is rendered independently
All shared logic lives in services (see services/index.js), which are passed in
*/
export class Page {
    /*
    @param services - the object returned by createServices()
    @param addMenu - false for pages without the nav menu (e.g., the log-in page)
    */
    constructor(services, { addMenu = true, showIndicatorOnLoad = true } = {}) {
        this.services = services;
        this.addMenu = addMenu;
        this.showIndicatorOnLoad = showIndicatorOnLoad;

        this.constants = CONSTANTS;
        this.nonEditingUserRoles = NON_EDITING_USER_ROLES;
        this.entryMetaFields = ENTRY_META_FIELDS;

        // Shortcuts so subclasses can write this.api instead of this.services.api
        const { loader, modal, config, api, auth, tableInfo, form, cloneable, clipboard, duplicateTabs, maps, menu, unsavedChanges, climberSearch } = services;
        Object.assign(this, { loader, modal, config, api, auth, tableInfo, form, cloneable, clipboard, duplicateTabs, maps, menu, unsavedChanges, climberSearch });
    }

    /* ---- Hooks for subclasses ---- */

    /* The widgets on this page; each needs an async render() method */
    widgets() { return []; }

    /* Runs after app startup and before widgets render. Throw to stop the page loading */
    async beforeInit() { }

    /* Called by Ctrl+S. Override on pages that save */
    saveEdits() { }

    /* Called when the user lacks edit permission. Override to make the page read-only */
    toggleEditing({ allowEdits = null } = {}) { }

    /* ---- Lifecycle ---- */

    async init() {
        if (this.showIndicatorOnLoad) {
            this.loader.show('init');
        }
        try {
            await this.bootstrap();
            await this.beforeInit();

            // allSettled: one failing widget doesn't blank the whole page
            const results = await Promise.allSettled(this.widgets().map(w => w.render()));
            results
                .filter(r => r.status === 'rejected')
                .forEach(r => console.error('Widget failed:', r.reason));
        } finally {
            this.loader.hide('init'); // always runs, even if init failed
        }
    }

    /* App-wide startup shared by every page */
    async bootstrap() {
        this.auth.loadLoginInfo();

        // Kick off the environment request now; it resolves while the menu is built
        const envPromise = this.config.loadEnvironment(this.api);

        if (this.addMenu) this.menu.render();

        // Warn if this exact URL is already open in another tab (only on some pages)
        if (DUPLICATE_PAGE_NOTIFICATION_PATHS.includes(window.location.pathname)) {
            this.duplicateTabs.start();
        }

        this.bindGlobalEvents();

        const userPromise = this.auth.loadUserInfo();
        await Promise.all([envPromise, userPromise]);

        this.applyUserInfoToDom();

        // If the login session expired, block the page behind a log-in prompt
        const username = this.auth.userInfo.ad_username;
        if (this.addMenu && username !== 'test' && this.auth.sessionExpired(username)) {
            $('#bcpermits-main-content').empty();
            this.loader.hide();
            this.auth.showSessionExpiredModal();
        }

        // Anyone who isn't an active user goes to the log-in page (which is exempt)
        if (window.location.pathname !== '/index.html' && this.auth.userInfo.user_status_code != 2) {
            window.location = 'index.html';
            return;
        }

        // These need the user to be authenticated first
        await Promise.all([this.tableInfo.load(), this.config.loadValues(this.api)]);
    }

    /* ---- Page-level behavior shared by every page ---- */

    /* Reflect the logged-in user in the menu and show/hide role-specific elements */
    applyUserInfoToDom() {
        if (!this.auth.isAuthorized) return;
        const user = this.auth.userInfo;

        $('#username').text(`Hi, ${user.first_name}!`);

        // The change-password link doesn't exist on pages created with addMenu: false
        const $changePasswordButton = $('#change-password-button');
        if ($changePasswordButton.length) {
            $changePasswordButton[0].href = window.encodeURI(
                `${window.location.origin}/index.html?reset=true&id=${user.id}&referer=${window.location.href}`
            );
        }

        if (user.isAdmin) {
            // Unlock admin-only fields and nav items
            $('.admin-only-edit').removeClass('admin-only-edit');
            $('.admin-only-nav-item').removeClass('hidden');
        }
        // TODO: for non-admins, add an info button explaining why admin-only fields aren't editable
    }

    /* Show the "no edit privileges" modal if needed; returns whether editing is allowed */
    showDenyEditPermissionsMessage() {
        return this.auth.warnIfCannotEdit({
            onDismiss: () => this.toggleEditing({ allowEdits: false })
        });
    }

    /* Reset the URL to its base (no query string or hash) and re-register the duplicate-tab listener */
    resetURL() {
        window.history.replaceState({}, '', new URL(window.location.origin + window.location.pathname));
        this.duplicateTabs.reset();
    }

    /* Document-level event handlers. Delegated, so they also work for elements added later */
    bindGlobalEvents() {
        // Generic behavior for selects, checkboxes and dates
        $(document).on('change', 'select.input-field', 
            e => this.form.onSelectChange(e));
        $(document).on('change', '.input-checkbox', 
            e => this.form.onCheckboxChange(e));
        $(document).on('blur', '.input-field[type=date]', 
            e => {
                if ($(e.target).closest('.cloneable').length) return; // ignore templates
                this.form.onDateFieldChange(e);
        });

        // "Copy error text" button inside error modals
        $(document).on('click', `${this.modal.selector} .copy-error-text-button`, e => {
            const $button = $(e.target).closest('button');
            const errorText = $button.closest('.modal-body').find('.modal-error-text-container').text();
            this.clipboard.copy(errorText, { triggeringElement: $button, tooltipContainer: this.modal.selector });
        });

        // Ctrl+S saves. Use keydown so the default "save file" dialog can be prevented
        $(document).keydown(e => {
            if (e.ctrlKey && e.key.toLowerCase() === 's') {
                e.preventDefault();
                e.returnValue = false;
                this.saveEdits();
                return false;
            }
        });

        // Enter triggers the click handler of whatever focusable element has focus
        $(document).keyup(e => {
            e.stopPropagation();
            const events = $._data(e.target, 'events'); // jQuery's registered handlers for the target
            if (e.key === 'Enter' && events && events.click && !$(e.target).is('.no-click-trigger-on-enter')) {
                $(e.target).click();
            }
        });
    }

    showUnexpectedError(error='') {
        // If there is an error, make it make sense in the message context 
        const errorStr = error ? `: ${error}` : '';
        
        const contactStr = this.api.getDBContactMessage();
        this.modal.show(
            'An unexpected error occurred while saving data to the' + 
            ` database${errorStr}. Make sure you're still connected to` + 
            ` the NPS network and try again. ${contactStr} if the problem` + 
            ' persists.', 
            'Unexpected error'
        );
    }
}