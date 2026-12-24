<?php
/**
 * Plugin Name: Jongo - WP Rocket page cache only
 * Description: Keeps WP Rocket's beacon-driven front-end optimisations (critical images, automatic lazy rendering, preconnect) off until they pass visual QA on staging. See jongo-os docs/wordpress-performance.md. Delete this file to allow them.
 */
defined('ABSPATH') || exit;
add_filter('rocket_above_the_fold_optimization', '__return_false');
add_filter('rocket_lrc_optimization', '__return_false');
add_filter('rocket_preconnect_external_domains_optimization', '__return_false');
