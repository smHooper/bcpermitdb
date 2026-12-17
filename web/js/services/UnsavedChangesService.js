/*
Turns the browser's "leave page?" prompt on or off. Modern browsers ignore custom
messages, so the listener has to be registered only while there are unsaved edits
*/
export class UnsavedChangesService {
    constructor() {
        // One stable handler reference so add/removeEventListener match up
        this.handler = e => this.onBeforeUnload(e);
    }

    onBeforeUnload(e) {
        e.preventDefault(); // this is what triggers the browser's canned prompt
        e.returnValue = 'You have unsaved edits. Are you sure you want to leave this page?';
    }

    /* Call with true when edits exist, false once they're saved or discarded */
    toggle(shouldTurnOn = false) {
        if (shouldTurnOn) {
            window.addEventListener('beforeunload', this.handler); // adding twice is a no-op
        } else {
            window.removeEventListener('beforeunload', this.handler);
        }
    }
}