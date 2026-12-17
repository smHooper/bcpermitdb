import { sortDataArray } from '../utils/helpers.js';

/*
Animate an element's numeric text from 0 up to its final value.
From: https://jshakespeare.com/simple-count-up-number-animation-javascript-react/
*/
export function animateCountUp(el, nFrames, frameDuration, easeFunction = t => t, maxVal = null) {
    let frame = 0;
    const countTo = maxVal || parseInt(el.innerHTML, 10);

    const counter = setInterval(() => {
        frame++;
        // Progress (0-1) is passed through the easing function to get a curve
        const progress = easeFunction(frame / nFrames);
        const currentCount = Math.round(countTo * progress);

        // Only touch the DOM when the number changes
        if (parseInt(el.innerHTML, 10) !== currentCount) el.innerHTML = currentCount;

        if (frame === nFrames) clearInterval(counter);
    }, frameDuration);
}

/* Run the count-up animation on every .count-up element */
export function runCountUpAnimations(animationDuration = 500, framesPerSecond = 60, easeFunction = t => t * (2 - t)) {
    const frameDuration = 1000 / framesPerSecond;
    const nFrames = Math.round(animationDuration / frameDuration);
    for (const el of $('.count-up')) {
        animateCountUp(el, nFrames, frameDuration, easeFunction);
    }
}


/*
Fill an HTML table from an array of objects, using the table's tr.cloneable row as a
template ({fieldName} placeholders are replaced with values). Optionally sorts first.
Returns the (sorted) data
*/
export function sortDataTable($table, data, { sortField = null, ascending = true, $rowCounter = $('') } = {}) {
    // Clear existing rows (but keep the template row)
    const $tableBody = $table.find('tbody');
    $tableBody.find('tr:not(.cloneable)').remove();

    if (sortField) data = sortDataArray(data, sortField, { ascending });

    // Build one row per record from the template
    const cloneableHTML = $tableBody.find('tr.cloneable').prop('outerHTML');
    for (const info of data) {
        let html = cloneableHTML.slice();
        for (const fieldName in info) {
            html = html.replaceAll(`{${fieldName}}`, info[fieldName] || '');
        }
        $(html).appendTo($tableBody).removeClass('hidden cloneable');
    }

    // Update the row counter, using the dashboard card's counter by default
    if (!$rowCounter.length) {
        $rowCounter = $table.closest('.dashboard-card').find('.dashboard-card-header > .table-row-counter');
    }
    if ($rowCounter.length) $rowCounter.text(data.length);

    return data;
}