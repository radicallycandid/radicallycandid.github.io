/**
 * Theme toggle functionality for light/dark mode support.
 *
 * Features:
 * - Respects system preference (prefers-color-scheme)
 * - Persists user preference in localStorage
 * - Creates a toggle button in the top-right corner
 * - Applies theme immediately to prevent flash of wrong theme
 *
 * @module theme
 */
(function () {
    'use strict';

    /** @const {string} Key used to store theme preference in localStorage */
    const STORAGE_KEY = 'theme-preference';

    /**
     * Read the saved theme. Accessing localStorage throws when the browser
     * blocks site data (Chrome with cookies blocked, some private modes),
     * and an uncaught throw here would leave the page with no theme and no
     * toggle. Without storage the theme follows the system and the toggle
     * still works for the visit.
     *
     * @returns {string | null} The saved theme, or null.
     */
    function readStored() {
        try {
            return localStorage.getItem(STORAGE_KEY);
        } catch (e) {
            return null;
        }
    }

    /** @param {'light' | 'dark'} theme - The theme to save, if storage allows. */
    function writeStored(theme) {
        try {
            localStorage.setItem(STORAGE_KEY, theme);
        } catch (e) {
            /* storage blocked: the choice lasts until the page is left */
        }
    }

    /**
     * Get the user's color preference.
     * Checks localStorage first, then falls back to system preference.
     *
     * @returns {'light' | 'dark'} The preferred color theme.
     */
    function getColorPreference() {
        const stored = readStored();
        if (stored) {
            return stored;
        }
        return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    }

    /**
     * Save and apply a theme preference.
     *
     * @param {'light' | 'dark'} theme - The theme to set.
     */
    function setPreference(theme) {
        writeStored(theme);
        reflectPreference(theme);
    }

    /**
     * Apply a theme to the document.
     * Sets the data-theme attribute on the root element.
     *
     * @param {'light' | 'dark'} theme - The theme to apply.
     */
    function reflectPreference(theme) {
        document.documentElement.setAttribute('data-theme', theme);
    }

    /**
     * Create and insert the theme toggle button.
     * Button displays sun/moon icons and toggles between themes on click.
     */
    function createToggleButton() {
        const toggle = document.createElement('button');
        toggle.className = 'theme-toggle';
        toggle.setAttribute('aria-label', 'Toggle theme');
        // Emoji sun/moon (not line SVGs), matching the Meditations toggle.
        toggle.innerHTML =
            '<span class="sun">☀️</span>' +
            '<span class="moon">🌙</span>';
        var nav = document.querySelector('.site-nav');
        if (nav) {
            nav.appendChild(toggle);
        } else {
            document.body.appendChild(toggle);
        }

        toggle.addEventListener('click', function () {
            const current = document.documentElement.getAttribute('data-theme') || getColorPreference();
            const next = current === 'dark' ? 'light' : 'dark';
            setPreference(next);
        });
    }

    // Set theme immediately to prevent flash of unstyled content
    reflectPreference(getColorPreference());

    // Create toggle button once DOM is ready
    window.addEventListener('DOMContentLoaded', createToggleButton);

    // Sync with system preference changes (only if user hasn't set a preference)
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', function (event) {
        if (!readStored()) {
            reflectPreference(event.matches ? 'dark' : 'light');
        }
    });
})();
