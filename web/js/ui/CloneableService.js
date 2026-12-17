/*
Repeating sections built by cloning a hidden ".cloneable" template: list items in a
<ul> and cards in an accordion. Gives each clone unique IDs so labels, collapses and
dependent fields keep pointing at the right elements
*/
export class CloneableService {
	constructor({form}) {
		this.form = form; // for setDefaultValue()
	}

	/* Add an <li> to a list by cloning its li.cloneable template */
	addNewListItem($ul, {dbID = null, parentDBID = null, newItemClass = ''} = {}) {
		const $cloneable = $ul.find('li.cloneable');
		const $newItem = $cloneable.clone(true) // true: keep data and events
			.removeClass('cloneable hidden')
			.attr('aria-hidden', false);

		// Build a unique ID: by DB ID if the record exists, otherwise by index
		let itemIndex = $ul.find('li:not(.cloneable)').length;
		let newItemID = `${$ul.attr('id')}-${itemIndex}`;
		if (isNaN(dbID) || dbID === null) {
			while ($('#' + newItemID).length) {
				itemIndex++;
				newItemID = `${$ul.attr('id')}-${itemIndex}`;
			}
		} else {
			newItemID = `${$ul.attr('id')}-${dbID}`;
		}
		$newItem.attr('id', newItemID);

		if (parentDBID !== null) $newItem.data('parent-table-id', parentDBID);
		if (dbID !== null) $newItem.attr('data-table-id', dbID);

		// Suffix child IDs so they're unique across items
		const itemTag = (dbID ? dbID + '-' : '') + itemIndex;
		for (const el of $newItem.find('.input-field, .attachment-input')) {
			el.id = `${el.id}-${itemTag}`;
			const $el = $(el);
			if ($el.data('dependent-target')) {
				$el.attr('data-dependent-target', `${$el.data('dependent-target')}-${itemTag}`);
			}
			if (!isNaN(dbID)) $el.attr('data-table-id', dbID);

			this.form.setDefaultValue($el);
		}

		// Point label "for" attributes at the renamed inputs
		for (const el of $newItem.find('label.generic-button')) {
			const $el = $(el);
			if ($el.prop('for')) $el.prop('for', `${$el.prop('for')}-${itemTag}`);
		}

		return $newItem.addClass(newItemClass).insertBefore($cloneable);
	}

	/* Add a card to an accordion by cloning its .card.cloneable template */
	addNewCard($accordion, {cardIndex = null, accordionName = null, cardLinkText = '', updateIDs = {}, show = true, newCardClass = ''} = {}) {
		$accordion = $($accordion); // accept a selector string too

		const $dummyCard = $accordion.find('.card.cloneable');
		if ($dummyCard.length === 0) {
			console.log('No dummy card found');
			return;
		}

		// Close any open cards
		$accordion.find('.card:not(.cloneable) .collapse.show').removeClass('show');

		// Elements inside the card get a suffix of <accordionName>-<cardIndex> so they're
		// distinguishable from elements in other cards
		accordionName = accordionName || $accordion.data('table-name');
		if (!cardIndex) {
			cardIndex = $accordion.find('.card').length - 1; // -1 because the cloneable is card 0
			while ($(`#card-${accordionName}-${cardIndex}`).length) cardIndex++;
		}
		const idSuffix = `${accordionName}-${cardIndex}`;

		const $newCard = $dummyCard.clone(true) // true: keep data and events
			.removeClass('cloneable hidden')
			.attr('id', `card-${idSuffix}`);

		// Header link -> collapse target
		$newCard.find('.card-header')
			.attr('id', `cardHeader-${idSuffix}`)
			.find('.card-link')
				.attr('href', `#collapse-${idSuffix}`)
				.attr('data-target', `#collapse-${idSuffix}`)
				.find('.card-link-label:not(select)')
					.text(cardLinkText || $dummyCard.find('.card-link-label').text());

		$newCard.find('.card-collapse')
			.attr('id', `collapse-${idSuffix}`)
			.attr('aria-labelledby', `cardHeader-${idSuffix}`)
			.addClass('validate-field-parent');

		$newCard.addClass(newCardClass).appendTo($accordion).fadeIn();

		// Give each input a unique ID and fix up its label and dependent-target links
		for (const el of $newCard.find('.input-field, .attachment-input')) {
			const $el = $(el);
			const newID = `${el.id}-${cardIndex}`;
			const dataTable = $el.data('table-name');

			// If this depends on an input inside a .cloneable, retarget it to the suffixed ID
			const $dependentTarget = $($el.attr('data-dependent-target'));
			if ($dependentTarget.length && $dependentTarget.closest('.cloneable').length) {
				$el.attr('data-dependent-target', `${$el.attr('data-dependent-target')}-${cardIndex}`);
			}

			$el.removeClass('error')
				.attr('id', newID)
				.siblings('.field-label')
					.attr('for', newID);
			if (dataTable in updateIDs) $el.attr('data-table-id', updateIDs[dataTable]);
			this.form.setDefaultValue($el);
		}

		for (const el of $newCard.find('label.generic-button, .field-label.checkbox-label')) {
			const $el = $(el);
			if ($el.prop('for')) $el.prop('for', `${$el.prop('for')}-${cardIndex}`);
		}

		// If the accordion's own table has an existing ID, store it on the card
		const accordionTableName = $accordion.data('table-name');
		if (accordionTableName in updateIDs) $newCard.attr('data-table-id', updateIDs[accordionTableName]);

		// Open the card after a brief delay (lets the fade-in start first)
		if (show) {
			setTimeout(() => {
				$newCard.find('.collapse:not(.show, .row-details-card-collapse)').siblings('.card-header').find('.card-link').click();
			}, 500);
		}
		return $newCard;
	}

	/*
	Set a card's header label. Uses the card's data-label-template if it has one
	(`names` is then {fieldName: value}); otherwise joins the values of its
	.card-label-field inputs (`names` is then an array of values)
	*/
	setCardLabel($card, names, {defaultText = '', joinCharacter = ' '} = {}) {
		const labelComponents = {};
		let labelText = '';
		const template = $card.data('label-template');
		const $cardLabel = $card.find('.card-link-label');

		if (template) {
			labelText = template;
			for (const field in names) labelText = labelText.replace(field, names[field]);
		} else {
			$card.find('.input-field.card-label-field').each((i, el) => {
				const $el = $(el);
				// For selects, use the option's text rather than its value
				const thisValue = $el.is('select') && ($el.val() || '').trim() != '' ?
					$el.find(`option[value="${$el.val()}"]`).html() :
					$el.val();
				const thisName = $el.attr('name');

				if (names.includes(thisName) && (thisValue || '').length && thisValue != ' ') {
					// data-card-label-index controls ordering; default to the order of `names`
					let index = $el.data('card-label-index');
					index = index == undefined ? names.indexOf(thisName) : index;
					// Don't overwrite a component if the indices were set inconsistently
					while (Object.keys(labelComponents).includes(String(index))) index++;
					labelComponents[index] = thisValue;
				}
			});

			// Sort by index in case the indices don't match the natural order
			const sortedComponents = Object.keys(labelComponents).sort().map(k => labelComponents[k]);

			// data-label-sep on the label overrides the default separator
			const cardHeaderSeparator = $cardLabel.data('label-sep');
			joinCharacter = cardHeaderSeparator != undefined ? cardHeaderSeparator : joinCharacter;

			// .label-with-index prefixes the card's position
			const indexText = $cardLabel.is('.label-with-index') ? `${$card.index()} - ` : '';
			const joinedText = indexText + sortedComponents.join(joinCharacter);

			if (sortedComponents.length === names.length) {
				labelText = joinedText;
			} else if ($cardLabel.text() !== defaultText) {
				labelText = defaultText;
			}
		}

		$cardLabel.fadeOut(250).fadeIn(250).delay(300).text(labelText);
	}

	/* Handler for a .card-label-field changing: rebuild the card's header text */
	onCardLabelFieldChange($field) {
		const $card = $field.closest('.card');
		if ($card.is('.cloneable')) return;

		// Collect the label fields' values; if any is empty, leave the label alone
		let names;
		if ($card.data('label-template')) {
			names = {};
			for (const el of $card.find('.card-label-field')) {
				if (el.value == null || el.value === '') return;
				names[el.name] = el.value;
			}
		} else {
			names = [];
			for (const el of $card.find('.card-label-field')) {
				if (el.value == null || el.value === '') return;
				names.push(el.value);
			}
		}

		const defaultText = $card.find('.card-link-label').text();
		this.setCardLabel($card, names, {defaultText});
	}
}