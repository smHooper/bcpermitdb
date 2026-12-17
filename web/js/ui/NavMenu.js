/*
Renders the header and sidebar navigation and wires up their own behavior
(collapse, account dropdown). App-wide hotkeys are NOT here: they live in Page
*/
export class NavMenu {
    constructor({ onLogout = () => { } } = {}) {
        this.onLogout = onLogout; // called when the log-out button is clicked
    }

    render() {
        // Header bar
        $('body').prepend(`
			<nav class="bcpermits-header-menu">
				<div class="header-menu-item-group">
					<button class="icon-button sidebar-collapse-button" title="Toggle sidebar menu">
						<div class="sidebar-collapse-button-line"></div>
						<div class="sidebar-collapse-button-line"></div>
						<div class="sidebar-collapse-button-line"></div>
					</button>
					<a class="home-button" role="button" href="dashboard.html">
						<img src="imgs/bcpermits_icon_50px.svg" alt="home icon">
					</a>
					<h4 class="page-title">DENA Backcountry Permit Portal</h4>
				</div>
				<div class="header-menu-item-group" id="username-container">
					<button id="show-user-options-button" class="generic-button icon-button" title="User account">
						<img id="username-icon" src="imgs/account_icon_50px.svg" alt="account icon">
						<label id="username"></label>
					</button>
					<div class="user-account-dropdown" role="">
						<button id="log-out-button" class="generic-button text-only-button w-100 centered-text account-button" title="Log out">Log out</button>
						<a id="change-password-button" class="generic-button text-only-button w-100 centered-text account-button" title="Reset password">Reset password</a>
					</div>
				</div>
			</nav>
		`);

        // Sidebar
        $('.main-container-with-sidebar').prepend(`
			<!-- nav sidebar -->
			<nav class="sidebar" role="navigation">
				<div class="sidebar-sticky">
					<div class="sidebar-background"></div>
					<ul class="sidebar-nav-group">

						<li class="nav-item selected">
							<a href="dashboard.html">
								<img class="sidebar-nav-item-icon" src="imgs/home_icon_50px.svg">
								<span class="sidebar-nav-item-label">home</span>
							</a>
						</li>

						<li class="nav-item">
							<a href="climbers.html">
								<img class="sidebar-nav-item-icon" src="imgs/climber_icon_50px.svg">
								<span class="sidebar-nav-item-label">climbers</span>
							</a>
						</li>

						<li class="nav-item">
							<a href="expeditions.html">
								<img class="sidebar-nav-item-icon" src="imgs/groups_icon_50px.svg">
								<span class="sidebar-nav-item-label">expeditions</span>
							</a>
						</li>

						<li class="nav-item">
							<a href="backcountry.html">
								<img class="sidebar-nav-item-icon" src="imgs/bcpermits_icon_50px.svg">
								<span class="sidebar-nav-item-label">backcountry</span>
							</a>
						</li>

						<li class="nav-item">
							<a href="query.html">
								<img class="sidebar-nav-item-icon" src="imgs/query_icon_50px.svg">
								<span class="sidebar-nav-item-label">query data</span>
							</a>
						</li>

						<li class="nav-item">
							<a href="briefings.html">
								<img class="sidebar-nav-item-icon" src="imgs/calendar_icon_50px.svg">
								<span class="sidebar-nav-item-label">briefing calendar</span>
							</a>
						</li>

						<li class="nav-item admin-only-nav-item hidden">
							<a href="users.html">
								<img class="sidebar-nav-item-icon" src="imgs/user_icon_50px.svg">
								<span class="sidebar-nav-item-label">manage users</span>
							</a>
						</li>

						<li class="nav-item admin-only-nav-item hidden">
							<a href="config.html">
								<img class="sidebar-nav-item-icon" src="imgs/settings_icon_50px.svg">
								<span class="sidebar-nav-item-label">configure app</span>
							</a>
						</li>

					</ul>

				</div>
			</nav>
		`);

        this._bindEvents();
        this.markSelected();
    }

    _bindEvents() {
        // Toggle the sidebar
        $('.sidebar-collapse-button').click(() => {
            $('.sidebar-collapse-button, nav.sidebar').toggleClass('collapsed');
        });

        // Auto-collapse the sidebar on narrow windows (992px content + 250px sidebar)
        $(window).resize(() => {
            const windowIsSmall = $(window).width() < 1242;
            const shouldCollapse = windowIsSmall || (!windowIsSmall && $('nav.sidebar').is('.collapsed'));
            $('.sidebar-collapse-button, nav.sidebar').toggleClass('collapsed', shouldCollapse);
        }).resize(); // trigger once in case the window is already small

        $('#show-user-options-button').click(() => {
            $('.user-account-dropdown').toggleClass('show');
        });

        $('#log-out-button').click(() => this.onLogout());

        // Close the account dropdown when the user clicks outside of it
        $(document).on('click', e => {
            const $openDrawer = $('.user-account-dropdown.show');
            const $target = $(e.target);
            if (!$target.is('.user-account-dropdown') && !$target.parents('#show-user-options-button').length && $openDrawer.length) {
                $openDrawer.collapse('hide');
            }
        });

        // Give nav links/buttons sequential tab indices
        let tabIndex = 0;
        for (const el of $('nav a, nav button')) {
            el.tabIndex = tabIndex++;
        }
    }

    /* Highlight the sidebar item for the current page */
    markSelected(pathname = window.location.pathname) {
        $('.sidebar-nav-group > .nav-item.selected').removeClass('selected');
        $('.sidebar-nav-group .nav-item > a')
            .filter((_, el) => el.href.endsWith(pathname.split('/').pop()))
            .parent()
            .addClass('selected');
    }
}