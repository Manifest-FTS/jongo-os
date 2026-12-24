<?php
// Fresh process: options (incl. licence) are re-read. CLI has no $is_apache, so set it before WP loads.
$_SERVER['HTTP_HOST'] = 'localhost'; $_SERVER['SERVER_SOFTWARE'] = 'Apache';
define('WP_USE_THEMES', false); require '/var/www/html/wp-load.php';
$GLOBALS['is_apache'] = true;
echo "valid_key=", var_export(rocket_valid_key(), true), "\n";
if (function_exists('set_rocket_wp_cache_define')) set_rocket_wp_cache_define(true);
rocket_generate_config_file();
flush_rocket_htaccess();
if (function_exists('rocket_generate_advanced_cache_file')) {
  $c = apply_filters('rocket_container', null);
  if ($c && $c->has('advanced_cache')) rocket_generate_advanced_cache_file($c->get('advanced_cache'));
}
rocket_clean_domain();
$o = get_option('wp_rocket_settings');
$show = []; foreach (['cache_mobile','do_caching_mobile_files','cache_logged_user','delay_js','remove_unused_css','minify_css','minify_js','lazyload','async_css','defer_all_js','emoji','cdn','manual_preload'] as $k) $show[$k] = $o[$k] ?? null;
echo json_encode($show), "\n";
