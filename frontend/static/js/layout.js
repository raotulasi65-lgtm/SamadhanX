const SMX_LAYOUT = (() => {
  const EMBLEM_SVG = `
    <svg class="brand-emblem" viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <rect x="4" y="4" width="56" height="56" rx="12" fill="#0B2545"/>
      <path d="M32 11L49 18V31.5C49 41.8 41.7 49.4 32 53C22.3 49.4 15 41.8 15 31.5V18L32 11Z" fill="#FFFFFF" fill-opacity="0.12" stroke="#FFFFFF" stroke-width="2.4"/>
      <path d="M23 32.5L29 38.5L41.5 25.5" stroke="#E87A1E" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="32" cy="18" r="2.6" fill="#7EE072"/>
    </svg>`;

  function setFontScale(px) {
    document.documentElement.style.setProperty('--base-font-size', `${px}px`);
    localStorage.setItem('smx_font_size', String(px));
  }

  function applySavedFontScale() {
    const saved = parseInt(localStorage.getItem('smx_font_size') || '15', 10);
    if (saved >= 13 && saved <= 18) {
      document.documentElement.style.setProperty('--base-font-size', `${saved}px`);
    }
  }

  function ensureI18nLoaded(cb) {
    if (typeof SMX_I18N !== 'undefined') {
      if (cb) cb();
      return;
    }
    const existing = document.querySelector('script[src="/static/js/i18n.js"]');
    if (existing) {
      if (cb) existing.addEventListener('load', cb, { once: true });
      return;
    }
    const s = document.createElement('script');
    s.src = '/static/js/i18n.js';
    s.onload = () => { if (cb) cb(); };
    document.head.appendChild(s);
  }

  function _isEnglishOnly() {
    const p = document.body && document.body.dataset && document.body.dataset.portal;
    return p === 'officer' || p === 'admin' || p === 'employee';
  }

  function _tr(key, fallback) {
    if (_isEnglishOnly()) return fallback;
    return (typeof SMX_I18N !== 'undefined') ? SMX_I18N.t(key, fallback) : fallback;
  }

  function renderPublicHeader(activePath = '/', showPrimaryNav = true) {
    const user = SMX_API.getUser();
    const engOnly = _isEnglishOnly();
    const dashUrl = user
      ? (user.role === 'admin' ? '/admin/dashboard' : user.role === 'officer' ? '/officer/dashboard' : '/citizen/dashboard')
      : null;

    const actionsHtml = user
      ? `<a href="${dashUrl}" class="btn btn-primary btn-sm" ${engOnly ? '' : 'data-i18n="btn_dashboard"'}>${_tr('btn_dashboard', 'My Dashboard')}</a>
         <button type="button" class="btn btn-outline btn-sm" id="smx-header-logout" ${engOnly ? '' : 'data-i18n="btn_logout"'}>${_tr('btn_logout', 'Sign Out')}</button>`
      : `<a href="/login" class="btn btn-outline btn-sm" ${engOnly ? '' : 'data-i18n="btn_login"'}>${_tr('btn_login', 'Login')}</a>
         <a href="/register" class="btn btn-saffron btn-sm" ${engOnly ? '' : 'data-i18n="btn_register"'}>${_tr('btn_register', 'Register')}</a>`;

    const navItems = [
      ['/', _tr('nav_home', 'Home'), 'nav_home'],
      ['/about', _tr('nav_about', 'About Us'), 'nav_about'],
      ['/how-it-works', _tr('nav_how', 'How It Works'), 'nav_how'],
      ['/track', _tr('nav_track', 'Track Complaint'), 'nav_track'],
      ['/contact', _tr('nav_help', 'Help and Support'), 'nav_help'],
    ];

    const langSelectHtml = engOnly ? '' : ((typeof SMX_I18N !== 'undefined')
      ? SMX_I18N.selectorHtml('smx-nav-lang')
      : `<select id="smx-nav-lang" aria-label="Select Language" style="background:#0b2545;color:#fff;border:1px solid rgba(255,255,255,0.32);border-radius:4px;padding:0.16rem 0.4rem;font-size:0.75rem;cursor:pointer;">
          <option value="en">English</option><option value="te">తెలుగు</option><option value="hi">हिन्दी</option>
          <option value="ta">தமிழ்</option><option value="kn">ಕನ್ನಡ</option><option value="ml">മലയാളം</option>
          <option value="mr">मराठी</option><option value="bn">বাংলা</option>
        </select>`);

    const header = document.getElementById('smx-header');
    if (!header) return;

    const mobileAuthNav = user
      ? `<li class="mobile-only-nav"><a href="${dashUrl}" ${engOnly ? '' : 'data-i18n="btn_dashboard"'}>${_tr('btn_dashboard', 'My Dashboard')}</a></li>`
      : `<li class="mobile-only-nav"><a href="/login" ${engOnly ? '' : 'data-i18n="btn_login"'} class="${activePath === '/login' ? 'active' : ''}">${_tr('btn_login', 'Login')}</a></li>
         <li class="mobile-only-nav"><a href="/register" ${engOnly ? '' : 'data-i18n="btn_register"'} class="${activePath === '/register' ? 'active' : ''}">${_tr('btn_register', 'Register')}</a></li>`;

    const primaryNavHtml = showPrimaryNav ? `
        <nav class="primary-nav" aria-label="Main navigation">
          <div class="container">
            <button type="button" class="mobile-menu-btn" id="smx-mobile-menu" aria-expanded="false">☰ Menu</button>
            <ul class="nav-links" id="smx-nav-links">
              ${navItems.map(([href, label, key]) => `<li><a href="${href}" ${engOnly ? '' : `data-i18n="${key}"`} class="${activePath === href ? 'active' : ''}">${label}</a></li>`).join('')}
              ${mobileAuthNav}
            </ul>
          </div>
        </nav>` : '';

    const langControlHtml = engOnly ? '' : `<label for="smx-nav-lang" style="font-size:0.74rem;" data-i18n="lang_label">${_tr('lang_label', 'Language:')}</label>${langSelectHtml}`;

    header.innerHTML = `
      <a href="#main-content" class="skip-link" ${engOnly ? '' : 'data-i18n="skip_link"'}>${_tr('skip_link', 'Skip to main content')}</a>
      <div class="tricolour-stripe" aria-hidden="true"></div>
      <div class="utility-bar">
        <div class="container">
          <div class="flex items-center gap-1 flex-wrap">
            <span class="demo-pill" ${engOnly ? '' : 'data-i18n="utility_badge"'}>${_tr('utility_badge', 'CITIZEN GRIEVANCE PORTAL')}</span>
            <span ${engOnly ? '' : 'data-i18n="utility_text"'}>${_tr('utility_text', 'SAMADHANX — Integrated Public Grievance Management')}</span>
          </div>
          <div class="utility-controls" aria-label="Language and accessibility controls">
            ${langControlHtml}
            <span style="margin-left:0.35rem;" ${engOnly ? '' : 'data-i18n="text_label"'}>${_tr('text_label', 'Text:')}</span>
            <button type="button" class="font-btn" data-fs="13" aria-label="Decrease text size">A-</button>
            <button type="button" class="font-btn" data-fs="15" aria-label="Default text size">A</button>
            <button type="button" class="font-btn" data-fs="17" aria-label="Increase text size">A+</button>
          </div>
        </div>
      </div>
      <div class="site-header">
        <div class="container brand-bar">
          <a href="${dashUrl || '/'}" class="brand-link" aria-label="SAMADHANX Home">
            ${EMBLEM_SVG}
            <div>
              <div class="brand-title">SAMADHANX</div>
              <div class="brand-tagline" ${engOnly ? '' : 'data-i18n="brand_tagline"'}>${_tr('brand_tagline', 'Citizen Grievance Redressal Portal')}</div>
            </div>
          </a>
          <div class="header-actions">${actionsHtml}</div>
        </div>
        ${primaryNavHtml}
      </div>
    `;

    header.querySelectorAll('.font-btn').forEach(btn => {
      btn.addEventListener('click', () => setFontScale(parseInt(btn.dataset.fs, 10)));
    });
    const langSel = header.querySelector('#smx-nav-lang');
    if (langSel) {
      ensureI18nLoaded(() => {
        langSel.value = SMX_I18N.getLang();
        SMX_I18N.applyTranslations();
      });
      langSel.addEventListener('change', (e) => {
        ensureI18nLoaded(() => SMX_I18N.setLang(e.target.value, true));
      });
    }
    const menuBtn = header.querySelector('#smx-mobile-menu');
    const navList = header.querySelector('#smx-nav-links');
    if (menuBtn && navList) {
      menuBtn.addEventListener('click', () => {
        const open = navList.classList.toggle('open');
        menuBtn.setAttribute('aria-expanded', String(open));
      });
    }
    const logoutBtn = header.querySelector('#smx-header-logout');
    if (logoutBtn) logoutBtn.addEventListener('click', SMX_API.logout);
  }

  function renderPublicFooter() {
    const footer = document.getElementById('smx-footer');
    if (!footer) return;
    const engOnly = _isEnglishOnly();
    const di = (k) => engOnly ? '' : `data-i18n="${k}"`;
    footer.innerHTML = `
      <footer class="site-footer">
        <div class="container">
          <div class="footer-grid">
            <div>
              <h4>SAMADHANX</h4>
              <p ${di('brand_tagline')}>${_tr('brand_tagline', 'Citizen Grievance Redressal Portal')}</p>
              <p class="text-xs" style="color:#9cb0c9;" ${di('footer_desc')}>${_tr('footer_desc', 'Integrated platform connecting citizens, department officers, and state administration.')}</p>
            </div>
            <div>
              <h4 ${di('footer_services')}>${_tr('footer_services', 'Citizen Services')}</h4>
              <ul>
                <li><a href="/citizen/submit" ${di('nav_submit')}>${_tr('nav_submit', 'Submit a Complaint')}</a></li>
                <li><a href="/track" ${di('nav_track')}>${_tr('nav_track', 'Track Complaint')}</a></li>
                <li><a href="/contact" ${di('nav_help')}>${_tr('nav_help', 'Help and Support')}</a></li>
              </ul>
            </div>
            <div>
              <h4 ${di('footer_access')}>${_tr('footer_access', 'Portal Access')}</h4>
              <ul>
                <li><a href="/login" ${di('btn_login')}>${_tr('btn_login', 'Login')}</a></li>
                <li><a href="/register" ${di('btn_register')}>${_tr('btn_register', 'Citizen Registration')}</a></li>
              </ul>
            </div>
            <div>
              <h4 ${di('footer_help')}>${_tr('footer_help', 'Help & Support')}</h4>
              <p><span ${di('footer_phone_label')}>${_tr('footer_phone_label', 'Phone:')}</span> <a href="tel:987654321" style="color:#fff;"><strong>987654321</strong></a><br><span ${di('footer_email_label')}>${_tr('footer_email_label', 'Email:')}</span> <a href="mailto:SamadhanX@gmail.com" style="color:#fff;"><strong>SamadhanX@gmail.com</strong></a><br><span ${di('footer_hours')}>${_tr('footer_hours', 'Hours: Mon–Sat, 9:00 AM – 6:00 PM')}</span></p>
            </div>
          </div>
          <div class="footer-bottom">
            <span ${di('footer_copy')}>${_tr('footer_copy', '© 2026 SAMADHANX Citizen Grievance Redressal Portal.')}</span>
            <span ${di('footer_langs')}>${_tr('footer_langs', 'Languages: English • తెలుగు • हिन्दी • தமிழ் • ಕನ್ನಡ • മലയാളം • मराठी • বাংলা')}</span>
          </div>
        </div>
      </footer>
    `;
  }

  function getSidebarItems(role) {
    if (role === 'citizen') {
      return [
        { section: _tr('citizen_portal', 'Citizen Portal'), i18n: 'citizen_portal' },
        { href: '/citizen/dashboard', label: _tr('home_dashboard', 'Home Dashboard'), i18n: 'home_dashboard' },
        { href: '/citizen/submit', label: _tr('raise_complaint', 'Submit Complaint'), i18n: 'raise_complaint' },
        { href: '/citizen/complaints', label: _tr('my_complaints', 'My Complaints'), i18n: 'my_complaints' },
        { href: '/citizen/track', label: _tr('nav_track', 'Track Complaint'), i18n: 'nav_track' },
        { href: '/citizen/reopen', label: _tr('confirm_reopen', 'Confirm / Reopen'), i18n: 'confirm_reopen' },
        { section: _tr('account_help', 'Account & Help'), i18n: 'account_help' },
        { href: '/citizen/notifications', label: _tr('notifications', 'Notifications'), i18n: 'notifications', badgeId: 'sb-notif-badge' },
        { href: '/citizen/profile', label: _tr('profile', 'Profile'), i18n: 'profile' },
        { href: '/citizen/help', label: _tr('nav_help', 'Help and Support'), i18n: 'nav_help' },
      ];
    }
    if (role === 'officer') {
      return [
        { section: 'Department Officer' },
        { href: '/officer/dashboard', label: 'Dashboard' },
        { href: '/officer/complaints', label: 'All Complaints' },
        { href: '/officer/groups', label: 'Complaint Groups' },
        { href: '/officer/high-priority', label: 'High Priority Issues' },
        { href: '/officer/verification', label: 'Citizen Verification' },
        { href: '/officer/team', label: 'Employee Management' },
        { href: '/officer/assign', label: 'Task Assignments' },
        { href: '/officer/delayed', label: 'Delayed Complaints' },
        { href: '/officer/analytics', label: 'Performance Reports' },
        { section: 'Account' },
        { href: '/officer/notifications', label: 'Notifications', badgeId: 'sb-notif-badge' },
        { href: '/officer/profile', label: 'Profile' },
      ];
    }
    return [
      { section: 'State Administration' },
      { href: '/admin/dashboard', label: 'State Overview' },
      { href: '/admin/complaints', label: 'All Complaints' },
      { href: '/admin/departments', label: 'Departments' },
      { href: '/admin/officers', label: 'Officer Management' },
      { href: '/admin/escalations', label: 'Delayed Complaints' },
      { href: '/admin/reassignments', label: 'Complaint Reassignments' },
      { href: '/admin/verification', label: 'Citizen Verification' },
      { href: '/admin/analytics', label: 'Reports' },
      { href: '/admin/audit-logs', label: 'Audit Logs' },
      { href: '/admin/settings', label: 'Settings' },
    ];
  }

  async function renderDashboardShell(user, activePath) {
    // Tag portal so i18n strictly stays English for Officer & Admin dashboards
    document.body.dataset.portal = user.role || 'citizen';
    // NO duplicate top primary-nav on any dashboard page — sidebar provides navigation!
    renderPublicHeader('', false);
    const sidebarEl = document.getElementById('smx-sidebar');
    if (!sidebarEl) return;

    const engOnly = _isEnglishOnly();
    const roleLabel = user.role === 'admin' ? 'Portal Administrator' : user.role === 'officer' ? 'Regional Officer' : _tr('role_citizen', 'Citizen Portal');
    const subInfo = user.role === 'officer' && user.profile
      ? `${user.profile.region_name || 'Region'} • ${user.profile.department_name || 'Dept'}`
      : (user.profile && user.profile.region_name) ? user.profile.region_name : user.email;

    const items = getSidebarItems(user.role);
    sidebarEl.className = 'sidebar';
    sidebarEl.innerHTML = `
      <div class="sidebar-role-banner">
        <div class="sidebar-role-tag" ${engOnly ? '' : 'data-i18n="role_citizen"'}>${SMX_UTILS.esc(roleLabel)}</div>
        <div class="sidebar-user-name">${SMX_UTILS.esc(user.full_name)}</div>
        <div class="sidebar-user-sub">${SMX_UTILS.esc(subInfo)}</div>
      </div>
      <ul class="sidebar-nav">
        ${items.map(item => {
          if (item.section) return `<li class="sidebar-section-label" ${(!engOnly && item.i18n) ? `data-i18n="${item.i18n}"` : ''}>${SMX_UTILS.esc(item.section)}</li>`;
          const isActive = activePath === item.href || (item.href !== '/admin/dashboard' && item.href !== '/officer/dashboard' && item.href !== '/citizen/dashboard' && activePath.startsWith(item.href + '/'));
          const badge = item.badgeId ? `<span class="sidebar-badge hidden" id="${item.badgeId}">0</span>` : '';
          return `<li><a href="${item.href}" class="${isActive ? 'active' : ''}"><span ${(!engOnly && item.i18n) ? `data-i18n="${item.i18n}"` : ''}>${SMX_UTILS.esc(item.label)}</span>${badge}</a></li>`;
        }).join('')}
      </ul>
      <div class="sidebar-footer">
        <button type="button" class="btn btn-outline-light btn-sm" style="width:100%;" id="smx-sb-logout" ${engOnly ? '' : 'data-i18n="btn_logout"'}>${SMX_UTILS.esc(_tr('btn_logout', 'Sign Out'))}</button>
      </div>
    `;

    const outBtn = sidebarEl.querySelector('#smx-sb-logout');
    if (outBtn) outBtn.addEventListener('click', SMX_API.logout);

    // Mobile drawer toggle
    const main = document.querySelector('.dashboard-main');
    if (main && !document.getElementById('smx-sb-toggle')) {
      const btn = document.createElement('button');
      btn.id = 'smx-sb-toggle';
      btn.type = 'button';
      btn.className = 'btn btn-outline btn-sm sidebar-toggle-mobile';
      btn.textContent = _tr('mobile_menu', '☰ Navigation Menu');
      btn.addEventListener('click', () => sidebarEl.classList.toggle('open'));
      main.prepend(btn);
    }

    if (!engOnly && typeof SMX_I18N !== 'undefined') {
      SMX_I18N.applyTranslations();
    }

    // Load unread notifications count
    try {
      const res = await SMX_API.get('/api/notifications/unread-count');
      const badge = document.getElementById('sb-notif-badge');
      if (badge && res.unread_count > 0) {
        badge.textContent = String(res.unread_count);
        badge.classList.remove('hidden');
      }
    } catch {}
  }

  applySavedFontScale();

  return { renderPublicHeader, renderPublicFooter, renderDashboardShell };
})();
