/*
Widget for display backcountry availability as a map
*/

import { getFormattedTimestamp, shiftDate } from '../utils/helpers.js';

export class OccupancyMap {

    constructor(
        // From createServices()
        { api, config, modal }, 
        occupancyRequest, // request made in daashboard page class
        partiesRequest,
        // Optional args
        {
            svgElementID = 'occupancy-map',
            onDateRequest = () => {},
            startDate = getFormattedTimestamp()
        }={}) {
        this.api = api;
        this.config = config;
        this.modal = modal;
        this.occupancy = occupancyRequest;
        this.parties = partiesRequest;
        this.$svg = $('#' + svgElementID);
        this.$selectionPanel = this.$svg
            .siblings('.selected-unit-parties-panel');
        this.onDateRequest = onDateRequest;
        
        this.unitJsonPath = '/assets/backcountry_units.json';
        this.cache = {};
        this.occupancyClasses = [25, 50, 75, 100].map(pct => `full-${pct}`);
        this.currentXhr = null;
        this.date = startDate;  // YYYY-MM-DD, local time
        this.$partyList = this.$selectionPanel.find('.unit-party-list');
        this.selectedUnit = 0;
        
        // constants
        this.UNIT_CLASS = 'unit';
        this.PARTY_ITEM_CLASS = 'selected-party-list-item'
    }

    async configureUnitMap(geojson, unitInfoResponse) {

        const SVG_NS = 'http://www.w3.org/2000/svg';

        // Alaska Albers-style conic equal-area projection
        const projection = d3.geoConicEqualArea()
            .parallels([55, 65])
            .rotate([154, 0])
            .fitWidth(800, geojson);

        const path = d3.geoPath(projection);
        const b = path.bounds(geojson);
        const pad = 4;
        const x0 = b[0][0], 
              y0 = b[0][1], 
              x1 = b[1][0], 
              y1 = b[1][1];

        // Native setAttribute keeps the camel-case 'viewBox' name intact
        this.$svg[0].setAttribute(
            'viewBox',
            `${x0 - pad} ${y0 - pad} ${x1 - x0 + 2 * pad} ${y1 - y0 + 2 * pad}`
        );

        const unitInfo = Object.fromEntries(
            (unitInfoResponse.data || []).map(row => [row.unit_number, row])
        )

        for (const f of geojson.features) {
            const properties = {
                ...f.properties, 
                ...unitInfo[f.properties.unit_number]
            }
            const unitNumber = f.properties.unit_number;
            const label = properties.unit_name;

            // SVG elements must be created with createElementNS, then wrapped
            var $path = $(document.createElementNS(SVG_NS, 'path'))
            .attr({
                'd': path(f),
                'class': 'unit',
                'tabindex': 0,
                'role': 'button',
                'aria-label': label,
                'data-unit-number': unitNumber,
                'name': properties.unit_name 
            })

            this.$svg.append($path);
        }
    }

    
    getNextDate({isPrevious=false}={}) { 
        // Let the page know the user advanced the date
        this.onDateRequest(shiftDate(this.date, isPrevious ? -1 : 1)); 
    }


    onNextButtonClick(e) {
        const $button = $(e.target).closest('button');
        this.getNextDate({isPrevious: $button.is('.previous-button')});
    }
    

    async selectUnit($unit, {toggleOff = true} = {}) {
        
        const thisUnitNumber = $unit.data('unit-number');

        const previousUnitNumber = $(`.${this.UNIT_CLASS}.selected`)
            .removeClass('selected') // remove selected class
            .data('unit-number');

        // The user selected the unit that was already selected so hide
        //  the selection panel and exit
        if (toggleOff && previousUnitNumber === thisUnitNumber) {
            this.$selectionPanel.removeClass('show');
            return;
        }

        $unit.addClass('selected');
        this.$svg.append($unit); // append to end so it shows on top
        //this.selectedUnit = thisUnitNumber;

        this.$partyList.empty();
        
        const requestedDate = this.date;
        const rows = await this.parties.get(requestedDate);
        // a newer date was requested while waiting for the occupancy request 
        //  to resolve
        if (requestedDate !== this.date) return; 

        const unitRows = rows.filter(
            ({ unit_number }) => unit_number == thisUnitNumber
        );
        for (const { permit_number, party_size } of unitRows) {
            this.$partyList.append(
                `<li class="${this.PARTY_ITEM_CLASS}">
                    <a href="permits.html?id=${permit_number}" target="_blank">
                        ${permit_number}
                    </a> - ${party_size} ${party_size > 1 ? 'people' : 'person'}
                </li>`
            )
        }
        this.$selectionPanel.addClass('show');
        this.$selectionPanel.find('.selected-unit-panel-header .unit-number')
                .text(thisUnitNumber);
        // this.$selectionPanel.find('.selected-unit-panel-header .unit-name')
        //    .text($unit.attr('name'));

    }


    /** 
     * Display the given date (called by the page). 
     **/
    async show(dateStr) {
        this.date = dateStr;
        const rows = await this.occupancy.get(dateStr);
        // a newer date was requested while waiting for the occupancy request 
        //  to resolve
        if (dateStr !== this.date) return;

        // Hide the party details panel
        //this.$selectionPanel.removeClass('show');
        const $selectedUnit = this.$svg.find('.unit.selected');
        if ($selectedUnit.length) {
            this.selectUnit($selectedUnit, {toggleOff: false});
        }

        // Toggle classes corresponding to the percent full for the 
        //  selected date
        const classStep = Math.round(
            1 / this.occupancyClasses.length * 100
        )

        // Remove all full- classes
        const allClasses = this.occupancyClasses.join(' '); // to remove all
        this.$svg.find('path').removeClass(allClasses);

        for (const { unit_number, quota, occupancy } of rows) {
            if (!occupancy) continue;

            // Get the class for coloring this unit. Classes are all full-<pct>
            //  where pct is a whole number (e.g., full-25, full-50, etc.)
            // A single party can exceed the quota, making the pct > 100, 
            //  so limit it to 100
            const pct = Math.min((occupancy * 100) / quota, 100);

            // Round up to the next step (assumes occupancy and quota are positive)
            const percentFull = Math.ceil(pct / classStep) * classStep;

            // Classes are full-<pct> (e.g., full-25, full-50)
            const fullClass = `full-${percentFull}`;

            this.$svg.find(
                `path[data-unit-number=${unit_number}]`
            ).addClass(fullClass);
        }
        const date = new Date(`${dateStr}T00:00`);
        this.$svg.closest('.dashboard-card')
            .find('.dashboard-header-date')
            .text(`${date.getMonth() + 1}/${date.getDate()}`)
    }

    
    bindEvents() {

        const $card = this.$svg.closest('.card')

        $card.find('.dashboard-card-header .next-button')
            .click(
                e => this.onNextButtonClick(e)
            );
        const unitClass = '.' + this.UNIT_CLASS;
        this.$svg
            .on('click', unitClass,
                e => { this.selectUnit($(e.target)) }
            )
            .on('keydown', unitClass, function (e) {
                if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    this.selectUnit($(e.target));
                }
            });
    }


    async render () {
        
        const $dateField = $('#date-input').val(this.date);

        
        $dateField.on('change', function () {
            this.date = $(this).val();
            this.show();
        });

        this.bindEvents();

        try {
            const [unitInfoResponse, geojson] = await Promise.all([
                this.api.queryDB(
                    { tables: ['backcountry_units'] }
                ),
                $.getJSON(this.unitJsonPath)
            ]);
            if (this.api.pythonReturnedError(
                unitInfoResponse, 
                {errorExplanation: 'There was a problem getting backcountry unit information'}
            )) {
                return;
            }

            this.configureUnitMap(geojson, unitInfoResponse);

            this.onDateRequest(this.date);

        } catch {
            console.log('Problem getting BC units')
        };

    }

}