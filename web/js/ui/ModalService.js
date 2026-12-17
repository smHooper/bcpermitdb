/*
Shows Bootstrap modals one at a time. Requests are queued, and the next modal is shown
when the current one finishes closing. The service owns the queue, so any page or widget
that receives this service shares it (no need to pass a queue around).
NOTE: message and title are inserted as HTML, so don't pass untrusted text
*/
export class ModalService {
    constructor({ selector = '#alert-modal' } = {}) {
        this.selector = selector;
        this.queue = [];
    }

    /* Footer button HTML for 'confirm', 'yes/no', or (default) 'alert' modals */
    getDefaultFooterButtons(modalType) {
        return (
            modalType === 'confirm' ?
            `<button 
                class="
                    generic-button 
                    secondary-button 
                    modal-button 
                    close-modal
                " 
                data-bs-dismiss="modal"
                type="button"
            >
                Cancel
            </button>
            <button 
                class="
                    generic-button 
                    modal-button 
                    close-modal 
                    confirm-button
                " 
                data-bs-dismiss="modal"
                type="button"
            >
                OK
            </button>
            `
            : modalType === 'yes/no' ?
            `<button 
                class="
                    generic-button 
                    secondary-button 
                    modal-button 
                    close-modal 
                    deny-button
                " 
                data-bs-dismiss="modal"
                type="button"
            >
                No
            </button>
            <button 
                class="
                    generic-button 
                    modal-button 
                    close-modal 
                    danger-button 
                    confirm-button" 
                    data-bs-dismiss="modal"
                    type="button"
            >
                Yes
            </button>`
            : 
            // default is just an OK button
            `<button 
                class="
                    generic-button 
                    modal-button 
                    close-modal 
                    confirm-button
                " 
                data-bs-dismiss="modal"
                type="button"
            >
                OK
            </button>`
        );
    }

    /* Queue a modal and show it right away if none is currently showing */
    show(
        message,
        title,
        {
            modalType = 'alert',
            footerButtons = '',
            dismissable = true,
            eventHandlerCallable = () => { } // runs after the modal HTML is in the DOM (use it to bind handlers)
        } = {}
    ) {
        this.queue.push({ message, title, modalType, footerButtons, dismissable, eventHandlerCallable });

        // If one is open, its hidden handler will show the next one in the queue
        if ($(this.selector).hasClass('showing')) return;

        this._processQueue();
    }

    _processQueue() {
        if (!this.queue.length) return;

        const $modal = $(this.selector);
        const modalEl = $modal[0]; // BS5's API takes a raw DOM element, not a jQuery object
        const { 
                message, 
                title, 
                modalType, 
                footerButtons, 
                dismissable, 
                eventHandlerCallable 
            } = this.queue.shift();

        $modal.addClass('showing'); // marks the modal as busy

        const finalFooterButtons = footerButtons || this.getDefaultFooterButtons(modalType);

        // BS5 close button: .btn-close draws its own X, so no inner span/&times; is needed
        const closeButton = `
            <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
        `;

        $modal.html(`
            <div class="modal-dialog" role="document">
                <div class="modal-content">
                    <div class="modal-header">
                        <h1 class="modal-title fs-5">${title}</h1>
                        ${dismissable ? closeButton : ''}
                    </div>
                    <div class="modal-body">
                        <p>${message}</p>
                    </div>
                    <div class="modal-footer">
                        ${finalFooterButtons}
                    </div>
                </div>
            </div>
        `);

        // Dispose any instance left over from the previous queued modal.
        // BS5 caches instances per element and ignores new options on reuse.
        bootstrap.Modal.getInstance(modalEl)?.dispose();

        // Non-dismissable modals ignore backdrop clicks and the Esc key
        const modal = new bootstrap.Modal(
            modalEl,
            dismissable ? {} : { backdrop: 'static', keyboard: false }
        );

        // When this modal closes, clear the flag and show the next one ({ once: true } auto-removes the listener)
        modalEl.addEventListener('hidden.bs.modal', () => {
            $modal.removeClass('showing');
            this._processQueue();
        }, { once: true });

        modal.show(); // BS5 constructors no longer show the modal automatically

        eventHandlerCallable();
    }

}