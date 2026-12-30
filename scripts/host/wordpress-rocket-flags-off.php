<?php
// Page cache only: every front-end optimisation off (docs/wordpress-performance.md). No-op if WP Rocket has no settings yet.
$_SERVER['HTTP_HOST'] = 'localhost'; define('WP_USE_THEMES', false); require '/var/www/html/wp-load.php';
$o = get_option('wp_rocket_settings');
if (!is_array($o)) { echo "no existing settings\n"; return; }
$off = ['minify_css','minify_js','minify_concatenate_css','minify_concatenate_js','minify_google_fonts','defer_all_js','delay_js',
        'remove_unused_css','async_css','async_css_mobile','optimize_css_delivery','lazyload','lazyload_iframes','lazyload_youtube',
        'lazyload_css_bg_img','image_dimensions','emoji','embeds','preload_links','auto_preload_fonts','host_fonts_locally','cdn'];
foreach ($off as $k) if (array_key_exists($k, $o)) $o[$k] = 0;
$o['cache_mobile'] = 1; $o['do_caching_mobile_files'] = 1; $o['cache_logged_user'] = 0; $o['cache_ssl'] = 1; $o['manual_preload'] = 1;
update_option('wp_rocket_settings', $o);
echo "existing settings: optimisations off\n";
