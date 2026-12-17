// Composition root: the one place where services are created and wired together.
// Pages receive the returned object, so tests can pass in fakes instead

import { LoadingIndicator } from '../ui/LoadingIndicator.js';
import { ModalService } from '../ui/ModalService.js';
import { NavMenu } from '../ui/NavMenu.js';
import { MapService } from '../ui/MapService.js';
import { FormService } from '../ui/FormService.js';
import { CloneableService } from '../ui/CloneableService.js';
import { ClipboardService } from '../ui/ClipboardService.js';
import { ConfigService } from './ConfigService.js';
import { ApiService } from './ApiService.js';
import { AuthService } from './AuthService.js';
import { TableInfoService } from './TableInfoService.js';
import { ClimberSearchService } from './ClimberSearchService.js';
import { DuplicateTabService } from './DuplicateTabService.js';
import { UnsavedChangesService } from './UnsavedChangesService.js';

export function createServices() {
    // No dependencies
    const loader = new LoadingIndicator();
    const modal = new ModalService();
    const config = new ConfigService();
    const unsavedChanges = new UnsavedChangesService();

    // Depend on the above
    const api = new ApiService({ modal, config });
    const auth = new AuthService({ api, config, modal });
    const tableInfo = new TableInfoService({ api });
    const climberSearch = new ClimberSearchService({ api, config });
    const form = new FormService({ api, modal });
    const cloneable = new CloneableService({ form });
    const clipboard = new ClipboardService({ modal });
    const duplicateTabs = new DuplicateTabService({ modal });
    const maps = new MapService({ api });
    const menu = new NavMenu({ onLogout: () => auth.confirmLogout() });

    return {
        loader, modal, config, unsavedChanges,
        api, auth, tableInfo, climberSearch,
        form, cloneable, clipboard, duplicateTabs, maps, menu
    };
}