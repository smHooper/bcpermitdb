// services/DateCache.js
import { getFormattedTimestamp, shiftDate } from '../utils/helpers.js';


/** Caches per-date rows, loading a buffered window around requests. */
export class DatedCache {
	/**
	 * @param {Function} fetchRange - async (startISO, endISO) => rows.
	 *     Each row needs a `date` property ('YYYY-MM-DD').
	 * @param {Object} options
	 * @param {number} options.bufferDays - Days loaded on each side.
	 */
	constructor(fetchRange, {bufferDays = 14, dateColumn = 'date'} = {}) {
		this.fetchRange = fetchRange;
		this.bufferDays = bufferDays;
        this.dateColumn = dateColumn;
		this.byDate = new Map(); // ISO date -> Promise<rows>
	}


	/**
	 * Get the rows for one date, fetching a window around it if needed.
	 * @param {string} date - 'YYYY-MM-DD'
	 * @returns {Promise<Array>} Rows for that date (empty if none).
	 */
	get(date) {
		if (!this.byDate.has(date)) this._load(date);
		return this.byDate.get(date);
	}


	/** Forget everything (e.g., after an edit). Next get() refetches. */
	invalidate() {
		this.byDate.clear();
	}


	_load(date) {
		let start = shiftDate(date, -this.bufferDays);
		let end = shiftDate(date, this.bufferDays);

		// Trim already-cached dates off both ends to avoid refetching them
		while (start < date && this.byDate.has(start)) start = shiftDate(start, 1);
		while (end > date && this.byDate.has(end)) end = shiftDate(end, -1);

		// One request for the whole window, grouped by date when it arrives
		const request = this.fetchRange(start, end).then(({data}) => {
            // page handles errors because it has access to the ApiService.
            //  This .then() handler decomposes the request automatically, 
            //  which fails intentionally if {data} isn't in the response
			const grouped = new Map();
			for (let d = start; d <= end; d = shiftDate(d, 1)) {
                grouped.set(d, []);
            }
			for (const row of data) {
                grouped.get(
                    getFormattedTimestamp(new Date(row[this.dateColumn]))
                )?.push(row);
            }
            
            return grouped;
		});

		// Each uncached date gets its own promise derived from that request
		const added = new Map();
		for (let d = start; d <= end; d = shiftDate(d, 1)) {
			if (this.byDate.has(d)) continue;
			const promise = request.then(grouped => grouped.get(d));
			promise.catch(() => {}); // avoid unhandled-rejection noise
			added.set(d, promise);
			this.byDate.set(d, promise);
		}

		// On failure, forget these dates so the next get() retries
		request.catch(() => {
			for (const [d, promise] of added) {
				if (this.byDate.get(d) === promise) this.byDate.delete(d);
			}
		});
	}
}