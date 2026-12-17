import { parseURLQueryString } from '../utils/helpers.js';

/*
Warns the user when the same URL (including query string) is already open in another
tab/window. Each URL gets a BroadcastChannel: a new tab asks "is this open?" and any tab
that already has it open answers
*/
export class DuplicateTabService {
    constructor({ modal }) {
        this.modal = modal;
        this.channels = {};   // url -> BroadcastChannel (avoids duplicate channels per URL)
        this.currentURL = '';
    }

    start() {
        const url = window.location.href;

        // Give this tab/window a persistent ID so it can ignore its own messages
        const tabID = window.name || Math.random().toString(36).slice(2, 12);
        window.name = tabID;

        const openQuery = `is ${url} open?`;
        const openResponse = `${url} is open`;

        this.currentURL = url;
        let channel = this.channels[url];

        if (!channel) {
            channel = new BroadcastChannel(url);
            this.channels[url] = channel;

            channel.onmessage = e => {
                const data = e.data;

                // Another tab is asking: tell it we have this page open
                if (data.message === openQuery) {
                    channel.postMessage({ message: openResponse, url, tabID });
                }
                // Another tab says it has this page open: warn the user
                else if (data.message === openResponse && data.url === url && data.tabID !== tabID) {
                    this._showWarning();
                }
            };
        }

        // Ask whether any other tab already has this URL open
        channel.postMessage({ message: openQuery });
    }

    stop(url = this.currentURL) {
        const channel = this.channels[url];
        if (!channel) return; // nothing to stop (e.g., page isn't watched)
        channel.close();
        delete this.channels[url];
    }

    /* Re-register after the URL changes (e.g., after history.replaceState) */
    reset() {
        this.stop(this.currentURL);
        this.start();
    }

    _showWarning() {
        // Name the thing that's open, based on the page
        const pathName = window.location.pathname.replace(/\//g, '');
        const objectName =
            !parseURLQueryString().id ? 'Page' :
                pathName === 'expeditions.html' ? 'Expedition' :
                    pathName === 'climbers.html' ? 'Climber' :
                        pathName === 'briefings.html' ? 'Briefing' :
                            'Page';
        const lowerCaseName = objectName.toLowerCase();

        const message = `You already have this ${lowerCaseName} open in another browser tab/window.` +
            ` You can have the same ${lowerCaseName} open multiple times simultaneously, but changes` +
            ' you make will not be automatically synchronized. You must reload a' +
            ' tab/window to see changes you make in another browser tab/window.';
        this.modal.show(message, `${objectName} Already Open`);
    }
}