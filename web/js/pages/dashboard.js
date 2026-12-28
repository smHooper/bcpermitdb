// pages/dashboard.js — the page just assembles widgets
import { Page } from './Page.js';
import { createServices } from '../services/index.js';
import {DatedCache} from '../services/DatedCache.js';
import { OccupancyMap } from '../widgets/OccupancyMap.js';
import { AvailabilityTable } from '../widgets/AvailabilityTable.js';

import { 
        getFormattedTimestamp, 
        parseURLQueryString 
    } from '../utils/helpers.js';


/* main page class */
class BcPermitsDashboard extends Page {
    constructor(services) {
        super(services);
        
        const {startdate} = parseURLQueryString();
        this.occupancyDate = getFormattedTimestamp(
            startdate ? new Date(`${startdate} 00:00`) : new Date()
        );
        this.occupancy = new DatedCache(
			(start, end) => this._fetchOccupancy(start, end),
            {dateColumn: 'night'}
		);

        this.partiesPerNight = new DatedCache(
			(start, end) => this._fetchPartiesPerNight(start, end),
            {dateColumn: 'night'}
		);
        
    }


    _fetchOccupancy(startDate, endDate) {
        return this.api.postJSON(
            'flask/db/select/occupancy',
            {startDate, endDate}
        ).then(
            // check for an error
        );
    }


    _fetchPartiesPerNight(startDate, endDate) {
        return this.api.postJSON(
            'flask/db/select/parties_per_night',
            {startDate, endDate}
        ).then(
            // check for an error
        );
    }
    

    /* Change the shared date and update every widget that shows it. */
	setOccupancyMapDate(date) {
		this.occupancyDate = date;
		this.map.show(date);
	}


    setAvailabilityTableRange(startDate, endDate) {
        this.availabilityTable.show(startDate, endDate);
    }

    widgets() {
        // wrap in an anonymous function so that the OccupancyMap can reference 
        //  BcPermitsDashboard's `this`
        const onMapDateRequest = date => this.setOccupancyMapDate(date);
        this.map = new OccupancyMap(
                this.services, 
                this.occupancy,
                this.partiesPerNight,
                {
                    onDateRequest: onMapDateRequest,
                    startDate: this.occupancyDate
                }
        )
        const onTableDateRequest = (startDate, endDate) => 
            this.setAvailabilityTableRange(startDate, endDate);
        this.availabilityTable = new AvailabilityTable(
                this.services, 
                this.occupancy,
                {
                    onDateRequest: onTableDateRequest, 
                    startDate: this.occupancyDate
                }
        )
        return [this.map, this.availabilityTable];
    }
}

export const bcpermit = new BcPermitsDashboard(createServices());
bcpermit.init()