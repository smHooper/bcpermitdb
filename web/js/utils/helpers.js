// Pure helper functions: no DOM access and no app state

/* Format a date as 'YYYY-MM-DD' (date), 'H:MM' (time) or both (datetime) */
export function getFormattedTimestamp(
        date = new Date(), 
        {format = 'date'} = {}
    ) {
    const pad = n => ('0' + n).slice(-2); // 0-pad to two digits
    const dateString = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
    const timeString = `${date.getHours()}:${pad(date.getMinutes())}`;

    if (format === 'date') return dateString;
    if (format === 'time') return timeString;
    return `${dateString} ${timeString}`; // 'datetime' and anything unrecognized
}


export function shiftDate(isoDate, days, {returnDateObject = false} = {}) {
	// 'T00:00:00' parses as local time, avoiding UTC off-by-one errors
	const date = new Date(`${isoDate}T00:00:00`);
	date.setDate(date.getDate() + days);
    
    return getFormattedTimestamp(date);
}


/* Recursively copy arrays/objects (plain data only) */
export function deepCopy(inObject) {
    // Primitives and null are returned as-is
    if (typeof inObject !== 'object' || inObject === null) return inObject;

    const outObject = Array.isArray(inObject) ? [] : {};
    for (const key in inObject) {
        outObject[key] = deepCopy(inObject[key]);
    }
    return outObject;
}


/* null, undefined and '' all count as "no value" */
export function isNull(value) {
    return value === null || value === undefined || value === '';
}


/*
Check if two values are equal. null, undefined, and '' are all treated as null (and so
equal) because element.value and $element.val() return '' regardless of data type, which
would throw an error when saved to a non-string database field
*/
export function valuesAreEqual(value1, value2) {
    const nonNullCount = !isNull(value1) + !isNull(value2);

    // Both null-y
    if (nonNullCount === 0) return true;

    // Only one is null-y: treat null and false as equal, otherwise not equal
    if (nonNullCount === 1) return [value1, value2].includes(false);

    // Two objects would both stringify to '[object Object]' (false positive), so call them unequal
    if (typeof value1 === 'object' && typeof value2 === 'object' && !Array.isArray(value1) && !Array.isArray(value2)) {
        return false;
    }

    // Sort copies of arrays so order doesn't matter (and the caller's arrays aren't mutated)
    if (Array.isArray(value1)) value1 = [...value1].sort();
    if (Array.isArray(value2)) value2 = [...value2].sort();

    return value1.toString() === value2.toString();
}


/* Parse a URL query string (e.g., '?id=5&flag') into an object */
export function parseURLQueryString(queryString = window.location.search) {
    if (!queryString.length) return {};

    return Object.fromEntries(
        decodeURIComponent(queryString.slice(1))
            .split('&')
            .map(pair => {
                const match = pair.match(/=/);
                // No '=' means a bare flag, so use true as the value
                if (!match) return [pair, true];
                return [pair.slice(0, match.index), pair.slice(match.index + 1)];
            })
    );
}


/**
 * Convert integer strings to numbers so that '10' sorts after '9'.
 *
 * @param {*} value - A non-null field value.
 * @returns {*} A number for integer strings, otherwise the original value.
 */
function toComparable(value) {
    return /^\d+$/.test(value.toString()) ? parseInt(value, 10) : value;
}


/**
 * Compare two field values. Nulls sink regardless of sort direction.
 *
 * @param {*} valA - First value.
 * @param {*} valB - Second value.
 * @param {boolean} ascending - Sort direction.
 * @returns {number} Negative, zero or positive, as Array.sort expects.
 */
function compareValues(valA, valB, ascending) {
    // == null matches both null and undefined
    const aIsNull = valA == null;
    const bIsNull = valB == null;
    if (aIsNull || bIsNull) return aIsNull - bIsNull;

    const a = toComparable(valA);
    const b = toComparable(valB);
    return ((a > b) - (b > a)) * (ascending ? 1 : -1);
}


/**
 * Sort an array of objects by one or more fields. Later fields break ties in
 * earlier ones. Nulls always sink. Sorts in place.
 *
 * @param {Object[]} data - The array to sort.
 * @param {string|Object|Array<string|Object>} sortFields - A field name, a
 *     {field, ascending} object, or an array of either, in priority order.
 * @param {Object} [options] - Sort options.
 * @param {boolean} [options.ascending=true] - Default direction for fields
 *     that don't set their own.
 * @returns {Object[]} The same array, sorted.
 */
export function sortDataArray(data, sortFields, { ascending = true } = {}) {
    // Normalize every accepted input shape to [{field, ascending}, ...]
    const specs = [sortFields].flat().map((spec) =>
        typeof spec === 'string'
            ? { field: spec, ascending }
            : { ascending, ...spec }
    );

    return data.sort((a, b) => {
        // The first field that differs decides the order
        for (const { field, ascending: isAsc } of specs) {
            const result = compareValues(a[field], b[field], isAsc);
            if (result !== 0) return result;
        }
        return 0;
    });
}


export function print(i) {
    console.log(i);
}
