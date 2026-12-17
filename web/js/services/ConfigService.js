/*
Holds the environment name, DB schema and server-side app configuration.
The ApiService is passed to the load methods (rather than the constructor) 
because the ApiService itself reads this service's values when building error 
messages
*/
export class ConfigService {
    constructor() {
        this.values = {}; // config key/values from /flask/config
        this.environment = '';
        this.dbSchema = '';
        this.promise = new Promise(()=>{});
    }

    /* Get a single config value (undefined until loadValues() has finished) */
    get(key) {
        return this.values[key];
    }

    /* Get a single value AFTER loadValues() has finished */
    async asyncGet(key) {
        const response = await this.promise;
        return this.get(key);
    }

    /* Load the environment name; non-prod environments use a schema named after themselves */
    async loadEnvironment(api) {
        const response = await api.get('/flask/environment');
        if (api.pythonReturnedError(response)) return;

        this.environment = response;
        this.dbSchema = response === 'dev' ? response : 'public';
    }

    /* Load app configuration values */
    async loadValues(api) {
        this.promise = api.post('/flask/config');
        const response = await this.promise;
        if (api.pythonReturnedError(response, { errorExplanation: 'There was a problem retrieving the app configuration.' })) {
            return;
        }
        this.values = { ...response };
    }
}