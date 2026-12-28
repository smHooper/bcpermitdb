import { ENTRY_META_FIELDS } from '../constants.js';
import { deepCopy } from '../utils/helpers.js';

/* Database schema metadata (tables, columns, foreign keys) loaded from table_info_matview */
export class TableInfoService {
    constructor({ api }) {
        this.api = api;
        this.tables = {};      // {tableName: {foreignColumns: [], columns: {columnName: info}}}
        this.insertOrder = []; // table names in left-to-right relationship order
    }

    async load() {
        return true;
        const response = await this.api.queryDB({ tables: ['table_info_matview'] });

        // Each row describes one column of one table
        for (const info of response.data || []) {
            const tableName = info.table_name;

            if (!this.insertOrder.includes(tableName)) this.insertOrder.push(tableName);
            if (!(tableName in this.tables)) {
                this.tables[tableName] = { foreignColumns: [], columns: {} };
            }
            const table = this.tables[tableName];

            // Record each foreign key once
            const foreignColumnInfo = { foreignTable: info.foreign_table_name, column: info.column_name };
            if (
                info.foreign_table_name &&
                !table.foreignColumns.map(JSON.stringify).includes(JSON.stringify(foreignColumnInfo))
            ) {
                table.foreignColumns.push(foreignColumnInfo);
            }

            table.columns[info.column_name] = { ...info };

            // Also store entry-metadata columns under a table-prefixed name to make them distinguishable
            if (ENTRY_META_FIELDS.includes(info.column_name)) {
                const metaInfo = deepCopy(info);
                metaInfo.column_name = `${info.table_name}_${info.column_name}`;
                table.columns[metaInfo.column_name] = { ...metaInfo };
            }
        }
    }
}