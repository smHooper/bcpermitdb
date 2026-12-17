// Side-effect module: adds jQuery plugins and a Date method. Import it once (Page.js does)
// jQuery itself is still loaded as a classic <script> before any module runs

(function ($) {
    // Hide/show with the .hidden utility class AND set aria-hidden
    $.fn.ariaHide = function (isHiding = true) {
        return this.toggleClass('hidden', isHiding).attr('aria-hidden', isHiding);
    };

    // Same idea, but uses opacity: 0 (.transparent) instead of display: none
    $.fn.ariaTransparent = function (isHiding = true) {
        return this.toggleClass('transparent', isHiding).attr('aria-hidden', isHiding);
    };

    // Manually fire a delegated event (e.g., $(document).on('change', 'selector', ...))
    $.fn.triggerDelegatedEvent = function (eventType, delegate = document) {
        const e = $.Event(eventType);
        e.target = this[0]; // delegated handlers match against e.target
        $(delegate).trigger(e);
        return this;
    };

    // Fade an element out, then remove it from the DOM
    $.fn.fadeRemove = function ({ fadeTime = 500, onRemove = () => { } } = {}) {
        return this.fadeOut(fadeTime, () => {
            this.remove();
            onRemove();
        });
    };
})(window.jQuery);


// Return a new Date offset by a number of days
Date.prototype.addDays = function (days) {
    const date = new Date(this.valueOf());
    date.setDate(date.getDate() + days);
    return date;
};