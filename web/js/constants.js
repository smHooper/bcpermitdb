// App-wide constants that aren't configurable but are needed by several modules

const userRoleCodes = {
    dataEntry: 1,
    ranger: 2,
    admin: 3,
    superUser: 4,
    readOnly: 5,
    noLoginRanger: 6
};

export const CONSTANTS = {
    millisecondsPerDay: 1000 * 60 * 60 * 24,
    userRoleCodes,
    userStatusCodes: {
        active: 2,
        inactive: 1,
        disabled: -1
    }
};

// Roles that can view but not edit
export const NON_EDITING_USER_ROLES = [userRoleCodes.readOnly];

// Metadata columns present on every table
export const ENTRY_META_FIELDS = [
    'entry_time', 
    'entered_by', 
    'last_modified_time', 
    'last_modified_by'
];

// Leaflet map defaults
export const MAP_DEFAULTS = {
    center: [63, -150.9],
    zoom: 10,
    maxInitialZoom: 12, // don't zoom in past this when fitting bounds to markers
    maxZoom: 15
};

// Pages that warn the user if the same URL is already open in another tab
export const DUPLICATE_PAGE_NOTIFICATION_PATHS = [
    '/backcountry.html',
    '/briefings.html',
    '/climbers.html',
    '/config.html',
    '/expeditions.html'
];