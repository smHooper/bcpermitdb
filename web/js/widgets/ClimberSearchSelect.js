import '../utils/extensions.js'; // for $.fn.ariaHide

/*
A search box + <select> pair for finding a climber (used by the expeditions "Add Member"
modal and the climbers page's profile merge). One instance per search container;
$container wraps all the search/select elements
*/
export class ClimberSearchSelect {
    constructor({ climberSearch, api, $container }) {
        this.climberSearch = climberSearch;
        this.api = api;
        this.$container = $container;
        this.latestRequestId = 0; // used to ignore out-of-order responses
    }

    /* Search for searchString and fill the .climber-select options with the results */
    async fill(searchString, { excludeID = null } = {}) {
        const $c = this.$container;
        const $select = $c.find('.climber-select');
        const $guideOnly = $c.find('.guide-only-filter');
        const $sevenDayOnly = $c.find('.7-day-only-filter');

        $select.closest('.collapse').collapse('show');
        const $loadingIndicator = $c.find('.climber-search-option-loading-indicator').ariaHide(false);
        const $climberCount = $('.climber-search-result-count').text('').ariaHide(true);

        // If the user types quickly, an older response can arrive after a newer one.
        // Tag each request so only the latest one updates the UI
        const requestId = ++this.latestRequestId;
        const isLatest = () => requestId === this.latestRequestId;

        try {
            const response = await this.climberSearch.search({
                searchString,
                isGuide: $guideOnly.prop('checked'),
                is7Day: $sevenDayOnly.prop('checked')
            });
            if (!isLatest()) return;

            if (this.api.pythonReturnedError(response)) {
                console.log(response);
                return;
            }

            const result = response.data || [];
            $select.empty();

            if (result.length === 0) {
                $select.append('<option value="">No climbers match your search</option>');
                return;
            }

            // Placeholder first so a climber is never selected automatically
            $select.append('<option value="">Select climber to view</option>');
            let resultCount = result.length;
            for (const row of result) {
                if (row.id == excludeID) {
                    resultCount--; // don't offer the climber being merged into itself
                    continue;
                }
                $select.append(`<option value="${row.id}">${row.full_name}</option>`);
            }

            // Only show the count for real searches (3+ characters) or the guide filter
            if ($c.find('.climber-search-select-filter').val().length >= 3 || $guideOnly.prop('checked')) {
                $climberCount
                    .text(`${resultCount} climber${resultCount > 1 ? 's' : ''} found`)
                    .ariaHide(false);
            }
        } catch (err) {
            console.log('climber search failed: ' + (err.statusText || err));
        } finally {
            if (isLatest()) $loadingIndicator.ariaHide(true);
        }
    }

    /* Keyup handler for the search box: search if there's enough input, otherwise hide the select */
    onKeyup({ excludeID = null } = {}) {
        const $input = this.$container.find('.climber-search-select-filter');
        const searchString = $input.val();

        if (searchString.length >= 3 || this.$container.find('.guide-only-filter').prop('checked')) {
            return this.fill(searchString, { excludeID });
        }

        this.$container.find('.climber-select')
            .empty()
            .closest('.collapse')
            .collapse('hide');
        $('.climber-search-result-count').text('');
        $input.focus();
    }
}