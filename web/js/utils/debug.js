// Development-only helpers. Nothing in the app imports these by default

const BOOTSTRAP_EVENT_NAMES = ['show', 'shown', 'hide', 'hidden'];
const COLLAPSE_EVENTS = BOOTSTRAP_EVENT_NAMES.map(e => `${e}.bs.collapse`);
const MODAL_EVENTS = BOOTSTRAP_EVENT_NAMES.map(e => `${e}.bs.modal`);

/* Log Bootstrap collapse events for the collapse containing a selector */
export function toggleCollapseEventMonitoring(selector, toggleOn = true) {
    const $collapse = $(selector).closest('.collapse');
    for (const eventName of COLLAPSE_EVENTS) {
        $collapse.off(eventName);
        if (toggleOn) $collapse.on(eventName, () => console.debug('collapse event:', eventName));
    }
}

/* Log Bootstrap modal events for the alert modal */
export function toggleModalEventMonitoring(toggleOn = true, selector = '#alert-modal') {
    const $modal = $(selector);
    for (const eventName of MODAL_EVENTS) {
        $modal.off(eventName); // (the original "off" branch used the collapse event names by mistake)
        if (toggleOn) $modal.on(eventName, () => console.debug('modal event:', eventName));
    }
}
