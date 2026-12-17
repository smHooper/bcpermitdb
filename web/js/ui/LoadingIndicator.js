/*
Full-page loading indicator. Several callers can show it at once; it only hides when
every caller has called hide() (or hide() is called with no caller to force it off)
*/
export class LoadingIndicator {
    constructor({ indicatorSelector = '#loading-indicator', backgroundSelector = '#loading-indicator-background' } = {}) {
        this.indicatorSelector = indicatorSelector;
        this.backgroundSelector = backgroundSelector;
        this.callers = []; // who currently wants the indicator visible
    }

    show(caller) {
        this.callers.push(caller);
        $(this.indicatorSelector).removeClass('hidden');
        $(this.backgroundSelector).removeClass('hidden');
    }

    hide(caller) {
        if (caller === undefined) {
            this.callers = []; // no caller given: force the indicator off
        } else {
            this.callers = this.callers.filter(c => c !== caller);
        }

        // Only actually hide once nobody is waiting
        if (!this.callers.length) {
            $(this.indicatorSelector).addClass('hidden');
            $(this.backgroundSelector).addClass('hidden');
        }
    }
}
