/* Copy text to the clipboard and give the user feedback */
export class ClipboardService {
    constructor({ modal }) {
        this.modal = modal;
    }

    /*
    @param text - text to copy
    @param modalMessage - if given, confirm with a modal; otherwise show a "Copied!" tooltip
        on the triggering element (when it has data-toggle="tooltip")
    */
    copy(text, { modalMessage = '', triggeringElement = null, tooltipContainer = 'body' } = {}) {
        const clipboard = navigator.clipboard;

        // The Clipboard API only exists on secure (HTTPS) pages
        if (!clipboard) {
            this.modal.show(
                `Your browser refused access to the clipboard. This feature only works with a HTTPS connection. Right-click and copy from <a href="${text}">this link</a> instead.`,
                'Clipboard access denied'
            );
            return Promise.resolve();
        }

        const $trigger = $(triggeringElement);
        return clipboard
            .writeText(text)
            .then(() => {
                if (modalMessage) {
                    this.modal.show(modalMessage, 'Copy successful');
                } else if (($trigger.data('toggle') || '').match('tooltip')) {
                    // Flash a tooltip, then remove it
                    $trigger.tooltip({ title: 'Copied!', container: tooltipContainer, trigger: 'focus' }).tooltip('show');
                    setTimeout(() => $trigger.tooltip('dispose'), 2000);
                }
            })
            .catch(err => console.error(`Error copying text to clipboard: ${err}`));
    }
}