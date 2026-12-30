// {#
// SPDX-License-Identifier: LGPL-2.1-or-later
// SPDX-FileCopyrightText: 2026 Frank David Martínez Muñoz <mnesarco>
// SPDX-FileNotice: Part of FreeCAD.
// #}

document.addEventListener('DOMContentLoaded', function () {
    var table = document.getElementById('addons-table');
    var searchInput = document.getElementById('addon-search');

    if (!table || !searchInput) return;

    var countEl = document.getElementById('visible-count');
    var totalEl = document.getElementById('total-count');
    var allColsEl = document.getElementById('show-all-columns');
    var mainColsEl = document.getElementById('show-main-columns');
    var tables = document.querySelectorAll('.addons-table');
    var groups = document.querySelectorAll('.addon-group'); // one <tbody> per addon, branches as extra rows
    var total = groups.length;

    if (totalEl) totalEl.textContent = total;
    if (countEl) countEl.textContent = total;

    /* search with debounce */
    var timer;
    searchInput.addEventListener('input', function () {
        clearTimeout(timer);
        var q = this.value.toLowerCase().trim();
        timer = setTimeout(function () {
            var vis = 0;
            for (var i = 0; i < groups.length; i++) {
                var group = groups[i];
                var ok = !q || group.textContent.toLowerCase().indexOf(q) !== -1;
                group.style.display = ok ? '' : 'none';
                if (ok) vis++;
                var addonId = group.getAttribute('data-addon-id');
                if (addonId) {
                    var card = document.getElementById(addonId);
                    if (card) card.style.display = ok ? '' : 'none';
                }
            }
            /* hide secondary tables left without rows */
            for (var t = 0; t < tables.length; t++) {
                var card = tables[t] !== table && tables[t].closest('.detail-card');
                if (card) card.style.display = !q || tables[t].querySelector('.addon-group:not([style*="none"])') ? '' : 'none';
            }
            if (countEl) countEl.textContent = vis;
        }, 150);
    });

    /* column sort */
    tables.forEach(function (table) {
        var ths = table.querySelectorAll('th[data-sort]');
        for (var t = 0; t < ths.length; t++) {
            ths[t].addEventListener('click', (function (th) {
                return function () {
                    var col = parseInt(th.getAttribute('data-sort'));
                    var type = th.getAttribute('data-type') || 'string';
                    var rows = Array.prototype.slice.call(table.tBodies);
                    var asc = !th.classList.contains('sort-asc');
                    for (var j = 0; j < ths.length; j++) {
                        ths[j].classList.remove('sort-asc', 'sort-desc');
                    }
                    th.classList.add(asc ? 'sort-asc' : 'sort-desc');
                    rows.sort(function (a, b) {
                        // sort addons by their main branch row
                        var ca = a.rows[0].cells[col], cb = b.rows[0].cells[col];
                        var va = ca.getAttribute('data-value') || ca.textContent.trim();
                        var vb = cb.getAttribute('data-value') || cb.textContent.trim();
                        if (type === 'number') {
                            va = parseFloat(va) || 0;
                            vb = parseFloat(vb) || 0;
                        }
                        else {
                            va = va.toLowerCase();
                            vb = vb.toLowerCase();
                        }
                        if (va < vb) return asc ? -1 : 1;
                        if (va > vb) return asc ? 1 : -1;
                        return 0;
                    });
                    for (var k = 0; k < rows.length; k++) {
                        table.appendChild(rows[k]);
                    }
                };
            })(ths[t]));
        }
    });

    /* expand / collapse branches by clicking the addon row */
    document.addEventListener('click', function (e) {
        var row = e.target.closest('tr.addon-row');
        if (!row || e.target.closest('a')) return;
        row.parentNode.classList.toggle('expanded');
    });

    /* table links open the matching branch tab in the details card */
    document.addEventListener('click', function (e) {
        var link = e.target.closest('a[data-tab]');
        var tab = link && document.getElementById(link.getAttribute('data-tab'));
        if (tab) tab.click();
    });

    /* links that fill the search box */
    document.addEventListener('click', function (e) {
        var link = e.target.closest('a[data-search]');
        if (!link) return;
        searchInput.value = link.getAttribute('data-search');
        searchInput.dispatchEvent(new Event('input'));
    });

    /* keyboard shortcuts */
    document.addEventListener('keydown', function (e) {
        if (e.key === '/' && document.activeElement !== searchInput && document.activeElement.tagName !== 'INPUT') {
            e.preventDefault();
            searchInput.focus();
            searchInput.select();
        }
        if (e.key === 'Escape' && document.activeElement === searchInput) {
            searchInput.value = '';
            searchInput.dispatchEvent(new Event('input'));
            searchInput.blur();
        }
    });

    /* dark / light theme toggle */
    var btn = document.getElementById('theme-toggle');
    if (btn) {
        var html = document.documentElement;
        var icon = btn.querySelector('.ti');
        var label = btn.querySelector('.theme-label');
        function applyTheme(theme) {
            html.setAttribute('data-bs-theme', theme);
            if (icon) {
                icon.className = theme === 'dark' ? 'ti ti-sun' : 'ti ti-moon';
            }
            if (label) {
                label.textContent = theme === 'dark' ? 'Light' : 'Dark';
            }
        }
        var saved = localStorage.getItem('fpa-theme');
        if (saved) applyTheme(saved);
        btn.addEventListener('click', function () {
            var next = html.getAttribute('data-bs-theme') === 'dark' ? 'light' : 'dark';
            applyTheme(next);
            localStorage.setItem('fpa-theme', next);
        });
    }

    /* Columns toggle */
    function toggleColumns(advanced) {
        var ths = table.querySelectorAll('th[data-advanced-column]');
        for (var t = 0; t < ths.length; t++) {
            var col = parseInt(ths[t].getAttribute('data-advanced-column')) + 1;
            var cells = table.querySelectorAll(`td:nth-child(${col}), th:nth-child(${col})`);
            cells.forEach(cell => {
                cell.style.display = advanced === true ? '' : 'none';
            });
        }
        localStorage.setItem('table-columns', advanced ? 'all' : 'main');
    }

    if (!allColsEl || !mainColsEl) return;

    allColsEl.addEventListener('click', function () {
        toggleColumns(true);
    });

    mainColsEl.addEventListener('click', function () {
        toggleColumns(false);
    });

    toggleColumns(localStorage.getItem('table-columns') === 'all');

});