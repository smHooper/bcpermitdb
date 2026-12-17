import '../utils/extensions.js'; // for $.fn.ariaHide
import { getFormattedTimestamp, isNull } from '../utils/helpers.js';

/*
Behavior of .input-field elements: select options, default values, dependent
(show/hide) fields, validation, and reading/writing field values
*/
export class FormService {
	constructor({api, modal}) {
		this.api = api;
		this.modal = modal;
	}

	/* ---- Select options ---- */

	/* Fill a <select> with options from a DB query. Rows need name and value (or code) */
	async fillSelectOptions(selectElementID, sqlArgs, optionClassName = '') {
		try {
			const response = await this.api.queryDB(sqlArgs);
			if (this.api.pythonReturnedError(response)) {
				console.log(`fillSelectOptions() failed for ${selectElementID} with error: ` + response);
				return;
			}

			const $el = $('#' + selectElementID);
			for (const row of response.data || []) {
				$el.append(`<option class="${optionClassName}" value="${row.value || row.code}">${row.name}</option>`);
			}

			// Apply the select's default, if it has one
			const defaultValue = $el.data('default-value');
			if (defaultValue !== undefined) $el.val(defaultValue);
		} catch (err) {
			console.log(`fill select failed for ${selectElementID}: ${err.statusText || err}`);
		}
	}

	/*
	Fill every <select> on the page from its lookup table. The table is the select's
	data-lookup-table attribute, or its `name` + 's'. Resolves when all are filled
	*/
	fillAllSelectOptions(noFillClass = 'no-option-fill') {
		const promises = [];

		for (const el of $(`select:not(.${noFillClass})`)) {
			const $el = $(el);
			const placeholder = $el.attr('placeholder');
			const lookupTable = $el.data('lookup-table');
			const lookupTableName = lookupTable ? lookupTable : $el.attr('name') + 's';

			// With neither data-lookup-table nor name, the table name is 'undefineds'
			if (lookupTableName === 'undefineds') continue;

			if (placeholder) $el.append(`<option class="" value="">${placeholder}</option>`);

			const sqlArgs = {orderBy: [{table_name: lookupTableName, column_name: 'sort_order'}]};
			if ($el.is('.include-disabled-options')) {
				sqlArgs.tables = [lookupTableName];
			} else {
				// Disabled options have a null sort_order
				sqlArgs.where = {[lookupTableName]: [{column_name: 'sort_order', operator: 'IS NOT', comparand: 'NULL'}]};
			}

			promises.push(this.fillSelectOptions(el.id, sqlArgs));
		}

		return Promise.all(promises);
	}

	/* Human-readable text of a select's option value */
	selectValueToText(name, value) {
		return value ? $(`select.input-field[name="${name}"] option[value="${value}"]`).first().text() : '';
	}

	/* Set a select to its data-default-value, or to its empty "default" state */
	setDefaultValue($el) {
		$el = $($el);
		if (!$el.is('select')) return;

		const defaultValue = $el.data('default-value');
		if (defaultValue) {
			$el.val(defaultValue);
		} else {
			$el.val('').addClass('default');
		}
	}

	/* ---- Dependent fields ---- */

	/*
	Show/hide fields whose visibility depends on the value of a select or checkbox.
	Dependent fields declare data-dependent-target="#selectID" and data-dependent-value
	(values separated by '|', prefixed with '!' to negate, or '<blank>'). Recurses so
	dependents of dependents update too
	*/
	toggleDependentFields($select) {
		const selectID = '#' + $select.attr('id');

		const $dependentElements = $(`
			.collapse.field-container .input-field[data-dependent-target="{target}"],
			.collapse.field-container-row .input-field[data-dependent-target="{target}"],
			.collapse.accordion[data-dependent-target="{target}"],
			.collapse.add-item-container .add-item-button[data-dependent-target="{target}"]
		`.replace(/\{target\}/g, selectID));

		for (const el of $dependentElements) {
			const $thisField = $(el);
			const rawValue = $thisField.data('dependent-value');
			if (rawValue === undefined) continue;

			let dependentValues = rawValue.toString();
			if (!dependentValues) continue;

			const $thisContainer = $thisField.closest('.collapse.field-container, .collapse.field-container-row, .collapse.accordion, .collapse.add-item-container');

			// A leading '!' means "show when the value is NOT one of these"
			const notEqualTo = dependentValues.startsWith('!');
			dependentValues = dependentValues.replace('!', '').split('|').map(s => s.trim());

			// Current value of the controlling input (checkbox / multi-select / single value)
			const selectVal =
				$select.is('.input-checkbox') ? $select.prop('checked').toString() :
				$select.is('select') && $select.prop('multiple') ? $select.val() || [] :
				($select.val() || '').toString().trim();

			let show = dependentValues.some(v => Array.isArray(selectVal) ? selectVal.includes(v) : selectVal == v) ||
				(dependentValues[0] === '<blank>' && selectVal == '');
			if (notEqualTo) show = !show;

			$thisContainer.collapse(show ? 'show' : 'hide');

			// A newly shown select/checkbox may control its own dependents
			if (show && $thisField.is('select, .input-checkbox')) this.toggleDependentFields($thisField);
		}
	}

	/* ---- Generic change handlers (wired up by Page via delegated events) ---- */

	onSelectChange(e) {
		const $select = $(e.target);
		const value = $select.val();

		if (value == null || value == '') {
			$select.addClass('default'); // shows placeholder styling
		} else {
			$select.removeClass('default error');
			// Once a real option is chosen, remove the empty placeholder option
			if (!$select.is('.keep-default-option')) $select.find('option[value=""]').remove();
		}

		this.toggleDependentFields($select);
	}

	onCheckboxChange(e) {
		this.toggleDependentFields($(e.target));
	}

	/*
	Warn about suspicious years in date inputs. Typing a 2-digit year into a date input
	gives a date in the first century AD. Only inputs with .warn-future-year-date or
	.warn-previous-year-date are checked
	*/
	onDateFieldChange(e) {
		// Ignore changes triggered in code via .change()
		if (!e.originalEvent) return;

		const $input = $(e.target);
		const isoDateString = $input.val();
		if (!isoDateString) return;

		// JS mishandles years 0-99, so set the year explicitly
		let [year, month, day] = isoDateString.split('-');
		year = parseInt(year);
		const date = new Date(year, month - 1, day);
		date.setFullYear(year);

		const now = new Date();
		const prettyDateString = date.toLocaleDateString('en-US', {year: 'numeric', month: 'long', day: 'numeric'});
		let message = `You entered the date ${prettyDateString} for the year <strong>${year}</strong>.`;

		if ($input.is('.warn-future-year-date') && (now.getFullYear() + 1) < year) {
			message += ' Make sure this is the correct date before saving your edits.';
			this.modal.show(message, 'WARNING: Date Entered for the Year ' + year);
		} else if ($input.is('.warn-previous-year-date') && year < now.getFullYear()) {
			message += ' If entering a date using the keyboard, <strong>you must enter the full 4-digit year</strong>.';
			this.modal.show(message, 'WARNING: Date Entered for Previous Year');
		}
	}

	toggleRequiredOnInput($input, isRequired) {
		$input = $($input);
		$input.prop('required', isRequired);
		$input.siblings('.required-indicator').ariaHide(!isRequired);
	}

	/* ---- Clearing and validation ---- */

	/* Reset every .input-field inside `parent` to its default value/state */
	clearInputFields({parent = 'body', triggerChange = true, removeAccordionCards = false, excludeClass = '.ignore-on-clear'} = {}) {
		const $parent = $(parent);

		if (removeAccordionCards) {
			$parent.find('.accordion .card:not(.cloneable)').remove();
		}

		for (const el of $parent.find(`.input-field:not(${excludeClass})`)) {
			const $el = $(el);

			// Skip inputs inside .cloneable templates (can't be excluded in .find() because
			// there's always a non-cloneable element between the cloneable and the input)
			if ($el.closest('.cloneable').length) continue;

			const defaultValue = $el.data('default-value');
			if ($el.is('.input-checkbox')) {
				$el.prop('checked', defaultValue || false);
			} else if ($el.is('select')) {
				// Restore the placeholder option if it was removed
				const placeholderText = $el.attr('placeholder');
				if (placeholderText && !$el.find('option[value=""]').length) {
					$(`<option value="">${placeholderText}</option>`).insertBefore($el.find('option:first-child'));
				}
				el.value = defaultValue || '';
				$el.toggleClass('default', !defaultValue);
			} else {
				el.value = defaultValue || null;
			}

			// removeData() doesn't clear data-* attributes, so remove the attribute too
			$el.removeData('table-id').removeAttr('data-table-id');

			if (triggerChange) $el.change();
		}
	}

	/*
	Mark empty required fields with .error. Returns true if all are valid. On failure,
	opens the accordion card/tab containing the first invalid field and focuses it
	*/
	validateFields($parent, {focusOnField = true} = {}) {
		const $invalidFields = $parent
			.find('.input-field:required')
			.not('.hidden')
			.each((_, el) => {
				const $el = $(el);
				// Fields inside collapsed/hidden containers aren't validated
				const $hiddenParent = $el.parents('.collapse:not(.show, .card-collapse), .card.cloneable, .hidden');
				const hasValue = $el.is('.bcpermits-select2') ? $el.val().length : $el.val();
				$el.toggleClass('error', !hasValue && $hiddenParent.length === 0);
			})
			.filter('.error');

		if (!$invalidFields.length) return true;

		// Open any collapsed accordion cards containing invalid fields
		$invalidFields.parents('.card-collapse:not(.show)')
			.siblings('.card-header')
			.find('.card-link')
				.click();

		if (focusOnField) {
			const $firstError = $invalidFields.first().focus();

			// Switch to the tab containing the field, if any
			const parentTabID = $invalidFields.closest('.tab-pane').attr('id');
			if (parentTabID) $(`.nav-tabs .nav-link[href="#${parentTabID}"]`).click();

			$firstError.closest('.card').collapse('show');
		}
		return false;
	}

	/* ---- Reading, writing and reverting values ---- */

	/* Revert an input to its data-current-value (set when the input received focus) */
	revertInputValue($input, {removeDirty = false, triggerChange = false} = {}) {
		$input = $($input);
		$input.val($input.data('current-value'));

		if (removeDirty) $input.removeClass('dirty');
		if (triggerChange) $input.change();

		return $input;
	}

	/* Like revertInputValue, but understands checkboxes and ignores empty select values */
	resetRevertableField($input, {triggerChange = true} = {}) {
		const previousValue = $input.data('current-value');
		if ($input.is('[type=checkbox]')) {
			$input.prop('checked', previousValue === 'true');
		} else if ($input.is('select')) {
			if (previousValue) $input.val(previousValue);
		} else {
			$input.val(previousValue);
		}
		if (triggerChange) $input.change();
	}

	/*
	Set an input's value from a record. The input's `name` must match a key in `values`.
	Returns [$el, fieldName, value]
	*/
	setInputFieldValue(el, values, {dbID = null, triggerChange = false, elementData = null} = {}) {
		el.value = null; // clear regardless

		const $el = $(el);

		// Skip cloneable templates and missing data
		if ($el.closest('.card.cloneable').length || !values) return [$(null), null, null];

		// When rolling back edits, the table-id is already filled in
		if (dbID === null) dbID = $el.data('table-id');

		const isSelect = $el.is('select');
		const isCheckbox = $el.is('.input-checkbox');
		const fieldName = el.name.replace(/-\d+$/g, ''); // strip the numeric suffix added to cloned fields
		const value = values[fieldName];
		const valueIsNull = isNull(value);

		if (fieldName in values) {
			if (isCheckbox) {
				$el.prop('checked', value);
			} else if (isSelect) {
				$el.val(valueIsNull ? '' : value); // unfilled DB values show the default option
				$el.toggleClass('default', valueIsNull || value == '');
			} else if ($el.is('[type=date]') && !valueIsNull) {
				$el.val(getFormattedTimestamp(new Date(value)));
			} else {
				$el.val(value);
			}
		} else if (isSelect) {
			$el.addClass('default');
		}

		$el.attr('data-table-id', dbID);

		// Attach any extra data to the element
		if (elementData !== null) {
			for (const property in elementData) $el.data(property, elementData[property]);
		}

		if (triggerChange) {
			$el.change();
		} else if (isSelect || isCheckbox) {
			this.toggleDependentFields($el); // .change() would do this, so do it manually
		}

		return [$el, fieldName, value];
	}

	/* Read an input's value in a form suitable for saving to the database */
	getInputFieldValue($input) {
		const val = $input.val();
		return $input.is('.input-checkbox') ? $input.prop('checked') :
			// Empty date/time/number/select values must be null, since '' errors for non-string DB columns
			$input.is('[type=date], [type=datetime-local], [type=time], [type=number], select') && val === '' ? null :
			val;
	}
}