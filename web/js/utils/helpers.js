// Pure helper functions: no DOM access and no app state

/* Format a date as 'YYYY-MM-DD' (date), 'H:MM' (time) or both (datetime) */
export function getFormattedTimestamp(date = new Date(), { format = 'date' } = {}) {
    const pad = n => ('0' + n).slice(-2); // 0-pad to two digits
    const dateString = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
    const timeString = `${date.getHours()}:${pad(date.getMinutes())}`;

    if (format === 'date') return dateString;
    if (format === 'time') return timeString;
    return `${dateString} ${timeString}`; // 'datetime' and anything unrecognized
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


/*
Sort an array of objects by a field. Nulls always sink to the bottom. Sorts in place
and returns the same array
*/
export function sortDataArray(data, sortField, { ascending = true } = {}) {
    return data.sort((a, b) => {
        const valA = a[sortField];
        const valB = b[sortField];

        // Nulls go last regardless of sort direction
        const aIsNull = valA === null || valA === undefined;
        const bIsNull = valB === null || valB === undefined;
        if (aIsNull && bIsNull) return 0;
        if (aIsNull) return 1;
        if (bIsNull) return -1;

        // Compare integer strings as numbers ('10' > '9')
        const comparandA = valA.toString().match(/^\d+$/) ? parseInt(valA) : valA;
        const comparandB = valB.toString().match(/^\d+$/) ? parseInt(valB) : valB;
        return ((comparandA > comparandB) - (comparandB > comparandA)) * (ascending ? 1 : -1);
    });
}


export function print(i) {
    console.log(i);
}
