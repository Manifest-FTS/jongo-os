<?php
/**
 * Plugin Name: Jongo - load plugin assets only where used
 * Description: Stops The Events Calendar and WP Go Maps loading their CSS/JS (including DataTables from cdn.datatables.net) on pages that show no events or maps. Installed by Jongo; see jongo-os docs/wordpress-performance.md.
 *
 * Dequeue only: if anything else on the page depends on one of these handles,
 * WordPress still prints it as a dependency, so nothing that is needed is lost.
 * Logged-in users and wp-admin are untouched.
 */

defined('ABSPATH') || exit;

/** Text (post content + Elementor data) of the current singular page, or '' if not singular. */
function jongo_scope_page_text() {
    static $text = null;
    if ($text !== null) {
        return $text;
    }
    $text = '';
    $id = is_singular() ? get_queried_object_id() : 0;
    if ($id) {
        $text = (string) get_post_field('post_content', $id) . ' ' . (string) get_post_meta($id, '_elementor_data', true);
    }
    return $text;
}

function jongo_scope_is_event_page() {
    if (function_exists('tribe_is_event_query') && tribe_is_event_query()) {
        return true;
    }
    if (is_singular(['tribe_events', 'tribe_venue', 'tribe_organizer'])) {
        return true;
    }
    if (is_tax('tribe_events_cat') || is_post_type_archive('tribe_events')) {
        return true;
    }
    // Shortcodes, blocks or Elementor widgets from TEC / Event Tickets on an ordinary page.
    return (bool) preg_match('/\[(tribe|tec)[_-]|wp:(tribe|tec)[\/-]|tec_events_elementor|"widgetType":"(tribe|tec)/i', jongo_scope_page_text());
}

function jongo_scope_is_map_page() {
    return stripos(jongo_scope_page_text(), 'wpgmza') !== false
        || stripos(jongo_scope_page_text(), 'wp-google-maps') !== false;
}

function jongo_scope_has_table() {
    return (bool) preg_match('/\[table[\s\]]|tablepress|wp:tablepress/i', jongo_scope_page_text());
}

function jongo_scope_dequeue() {
    if (is_admin() || is_user_logged_in() || wp_doing_ajax() || (defined('REST_REQUEST') && REST_REQUEST)) {
        return;
    }
    $patterns = [];
    if (!jongo_scope_is_event_page()) {
        $patterns[] = '/^(tribe-|tec-)/';
    }
    if (!jongo_scope_is_map_page()) {
        $patterns[] = '/^(wpgmza|wpgmaps)/';
    }
    if (!jongo_scope_is_event_page() && !jongo_scope_is_map_page() && !jongo_scope_has_table()) {
        // DataTables here is registered by TEC (script) and swapped to cdn.datatables.net by WP Go Maps.
        // TablePress tables pick up its CSS (cell padding/width), so pages with tables keep it.
        $patterns[] = '/^datatables/';
    }
    $patterns = apply_filters('jongo_scope_dequeue_patterns', $patterns);
    if (!$patterns) {
        return;
    }
    foreach ([wp_scripts(), wp_styles()] as $deps) {
        foreach ((array) $deps->queue as $handle) {
            foreach ($patterns as $re) {
                if (preg_match($re, $handle)) {
                    $deps->dequeue($handle);
                    break;
                }
            }
        }
    }
}

// After WP Go Maps' legacy DataTables swap (priority 999), and again right before printing for late enqueues.
add_action('wp_enqueue_scripts', 'jongo_scope_dequeue', PHP_INT_MAX);
add_action('wp_print_styles', 'jongo_scope_dequeue', 0);
add_action('wp_print_scripts', 'jongo_scope_dequeue', 0);
add_action('wp_print_footer_scripts', 'jongo_scope_dequeue', 0);
