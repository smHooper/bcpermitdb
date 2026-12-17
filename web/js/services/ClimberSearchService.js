/* Builds the climber search SQL and runs fuzzy climber searches. No DOM access here */
export class ClimberSearchService {
    constructor({ api, config }) {
        this.api = api;
        this.config = config; // for the DB schema name
    }

    /* SQL for climber_info_view, ranked by how well the name matches searchString */
    getCoreClimberSQL({ searchString = '', queryFields = '*', whereClause = '' } = {}) {
        const dbSchema = this.config.dbSchema;

        // Make sure the fields needed for matching/sorting are always selected
        if (queryFields !== '*') {
            for (const field of ['id', 'first_name', 'middle_name', 'last_name', 'full_name']) {
                if (!queryFields.includes(field)) queryFields = `${queryFields}, ${field}`;
            }
        }

        // Strip everything but word characters (this also guards the interpolation below)
        searchString = searchString.replace(/\W/g, '');

        return searchString.length > 0 ?
            `
				SELECT
					*
				FROM
					(
						SELECT
							id,
							min(sort_order) AS first_sort_order
						FROM
							(
								WITH climber_names AS (
									SELECT
										regexp_replace(first_name, '\\W', '', 'g') AS re_first_name,
										regexp_replace(middle_name, '\\W', '', 'g') AS re_middle_name,
										regexp_replace(last_name, '\\W', '', 'g') AS re_last_name,
										regexp_replace(full_name, '\\W', '', 'g') AS re_full_name,
										${queryFields}
									FROM ${dbSchema}.climber_info_view
								)
								SELECT ${queryFields}, 1 AS sort_order FROM climber_names WHERE
									re_first_name ILIKE '${searchString}%'
								UNION ALL
								SELECT ${queryFields}, 2 AS sort_order FROM climber_names WHERE
									re_first_name || re_middle_name ILIKE '${searchString}%' AND
									re_first_name NOT ILIKE '${searchString}%'
								UNION ALL
								SELECT ${queryFields}, 3 AS sort_order FROM climber_names WHERE
									re_first_name || re_last_name ILIKE '${searchString}%' AND
									(
										re_first_name NOT ILIKE '${searchString}%' OR
										re_first_name || re_middle_name NOT ILIKE '${searchString}%'
									)
								UNION ALL
								SELECT ${queryFields}, 4 AS sort_order FROM climber_names WHERE
									re_last_name ILIKE '${searchString}%' AND
									(
										re_first_name NOT ILIKE '${searchString}%' OR
										re_first_name || re_middle_name NOT ILIKE '${searchString}%' OR
										re_first_name || re_last_name NOT ILIKE '${searchString}%'
									)
								UNION ALL
								SELECT ${queryFields}, 5 AS sort_order FROM climber_names WHERE
									re_middle_name || re_last_name ILIKE '${searchString}%' AND
									re_middle_name IS NOT NULL AND
									(
										re_first_name NOT ILIKE '${searchString}%' OR
										re_first_name || re_middle_name NOT ILIKE '${searchString}%' OR
										re_first_name || re_last_name NOT ILIKE '${searchString}%' OR
										re_last_name NOT ILIKE '${searchString}%'
									)
								UNION ALL
								SELECT ${queryFields}, 6 AS sort_order FROM climber_names WHERE
									similarity(re_full_name, '${searchString}%') > 0.5 AND
									(
										re_first_name NOT ILIKE '${searchString}%' OR
										re_first_name || re_middle_name NOT ILIKE '${searchString}%' OR
										re_first_name || re_last_name NOT ILIKE '${searchString}%' OR
										re_last_name NOT ILIKE '${searchString}%' OR
										re_middle_name || re_last_name NOT ILIKE '${searchString}%'
									)
							) t
						GROUP BY full_name, id
					) gb
				JOIN ${dbSchema}.climber_info_view ON gb.id = climber_info_view.id
				${whereClause}
				ORDER BY first_sort_order::text || full_name
			` :
            `
				SELECT
					*
				FROM ${dbSchema}.climber_info_view
				${whereClause}
			`;
    }

    /*
    Wrap the core query with row numbers for paging. Returns [pagedSQL, coreSQL].
    recordsPerSet was a property set by subclasses on the old base class; it's now an option
    */
    getClimberQuerySQL({ searchString = '', minIndex = 1, climberID = undefined, queryFields = '*', coreWhereClause = '', recordsPerSet = undefined } = {}) {
        const coreQuery = this.getCoreClimberSQL({ searchString, queryFields, whereClause: coreWhereClause });
        const maxIndex = minIndex + recordsPerSet - 1;

        // No page size: no filter. Otherwise filter by a single climber ID or by row range
        const whereClause = isNaN(maxIndex) ?
            '' :
            isNaN(climberID) ?
                `WHERE row_number BETWEEN ${minIndex} AND ${maxIndex}` :
                `WHERE id=${parseInt(climberID)}`;

        const sql = `SELECT * FROM (
				SELECT
					row_number() over(),
					*
				FROM (
					${coreQuery}
				) t1
			) t2
			${whereClause}
			ORDER BY row_number
			;`;

        return [sql, coreQuery];
    }

    /* Fuzzy-search climbers on the server. Resolves to the raw response */
    search({ searchString = '', isGuide = false, is7Day = false } = {}) {
        return this.api.postJSON('/flask/db/select/climbers', {
            search_string: searchString,
            is_guide: isGuide,
            is_7_day: is7Day,
            queryTime: (new Date()).getTime()
        });
    }
}