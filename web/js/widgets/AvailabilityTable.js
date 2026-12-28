import { 
        getFormattedTimestamp, 
        isNull,
        shiftDate,
        sortDataArray 
    } from '../utils/helpers.js';

export class AvailabilityTable {

    constructor(
        // From createServices()
        { api, config, modal }, 
        occupancyRequest, // request made in daashboard page class
        // Optional args
        {
            tableSelector = '.availability-table',
            onDateRequest = ()=>{},
            nDays = 5,
            maxUnit = 43, // only units 1-43 are typically displayed,
            startDate = getFormattedTimestamp()
        }={}){
        this.api = api;
        this.config = config;
        this.modal = modal;
        this.occupancy = occupancyRequest;
        this.onDateRequest = onDateRequest;
        this.nDays = nDays; // number of days to display
        this.maxUnit = maxUnit;

        this.$table = $(tableSelector);
        this.startDate = startDate;
        this.dataCellClass = 'data-cell'
        
    }


    getNextDate({isPrevious=false}={}) { 
        const newStart = shiftDate(this.startDate, isPrevious ? -1 : 1);
        
        // Let the page know the user advanced the date
        this.onDateRequest(newStart, shiftDate(newStart, this.nDays)); 
    }


    onNextButtonClick(e) {
        const $button = $(e.target).closest('button');
        this.getNextDate({isPrevious: $button.is('.previous-button')});
    }


    bindEvents() {
        
        const $card = this.$table.closest('.card')
        
        $card.find('.dashboard-card-header .next-button')
            .click(
                e => this.onNextButtonClick(e)
            );
    }


    async show(startDate, endDate) {
        this.startDate = startDate;
        let dates = [];
        let promises = [];
        for (let day=0; day < this.nDays; day++) {
            const thisDate = shiftDate(startDate, day);
            dates.push(new Date(`${thisDate}T00:00:00`));
            promises.push(this.occupancy.get(thisDate))
        }
        // a newer date was requested while waiting for the occupancy request 
        //  to resolve
        if (this.startDate !== startDate) return;
        
        // Get MM/DD string from a date
        const mmdd = (date) => `${date.getMonth() + 1}/${date.getDate()}`;

        const availabilityText = (availability, quota) => 
            isNull(quota) ? 
                '--' : 
            availability === 0 ? 
                'Full' :
                availability;

        try {
            const results = await Promise.all(promises);
            
            // replace the columns first. Do this after all promises have 
            //  resolved so that the table doesn't display the wrong dates if 
            //  there was a rejection
            const $headerRow = this.$table.find('thead tr');
            $headerRow.empty();
            $headerRow.append('<th>Unit</th><th>Quota</th>');
            for (const date_ of dates) {
                $headerRow.append(`<th>${mmdd(date_)}</th>`);
            }

            const $tbody = this.$table.find('tbody');
            $tbody.empty();
            // add unit and quota columns and first date
            for (const row of sortDataArray(results[0], 'unit_number')) {
                // skip anything higher than the ma
                if (row.unit_number > this.maxUnit) continue;
                
                const availability = row.quota - row.occupancy;
                $tbody.append(
                    `<tr>
                        <td>${row.unit_number}</td>
                        <td>${isNull(row.quota) ? 'None': row.quota}</td>
                        <td class=${this.dataCellClass}>
                            ${availabilityText(availability, row.quota)}
                        </td>
                    </tr>`
                );
            }
            for (const rows of results.slice(1)) {
                const sortedRows = sortDataArray(
                    rows, 
                    ['unit_number']
                );
                for (const i in sortedRows) {
                    const row = sortedRows[i];
                    const $tr = $tbody.find(`tr:eq(${i})`);
                    const availability = row.quota - row.occupancy;
                    $tr.append(
                        `<td class=${this.dataCellClass}>
                            ${availabilityText(availability, row.quota)}
                        </td>`
                    );
                }
            }
            
            // update dates in title
            this.$table.closest('.dashboard-card')
                .find('.dashboard-header-date')
                    .text(`${mmdd(dates[0])} - ${mmdd(dates[this.nDays - 1])}`)
        } catch(error) {
            console.error('Error retrieving availability data: ' + error);
        }
    }

    async render() {
        this.bindEvents();

        this.onDateRequest(
            this.startDate, 
            shiftDate(this.startDate, this.nDays - 1)
        );
    }
}