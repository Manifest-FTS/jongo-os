#!/bin/bash
# Enable WP Rocket 3.24 as a page cache only (no CSS/JS/image optimisation) on one WordPress container.
# Usage: wordpress-rocket-page-cache.sh <wordpress-container>
#        wordpress-rocket-page-cache.sh --rollback /root/wordpress-perf-backups/<container>-rocket-<ts>
# Installed in /usr/local/lib/jongo/ with its helpers (wordpress-rocket-*.php, jongo-wp-rocket-page-cache-only.php).
# Test before and after with wordpress-cache-test.py. See docs/wordpress-performance.md.
# Licence: keeps the site's own key if it has one, else copies the agency Infinite key from teach.lgbt.
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
PKG=/root/wordpress-incidents/vendor-reinstall-20261216/packages
LIC_SRC=wordpress-w59vqzik68ytf7u4jwh6qxis   # teach.lgbt, agency WP Rocket Infinite licence

if [ "${1:-}" = "--rollback" ]; then
  B=$2; C=$(cat $B/container); D=$(cat $B/docroot)
  docker exec -u www-data $C php -r '$_SERVER["HTTP_HOST"]="localhost"; define("WP_USE_THEMES",false); require "/var/www/html/wp-load.php"; require_once ABSPATH."wp-admin/includes/plugin.php"; deactivate_plugins("wp-rocket/wp-rocket.php"); echo "deactivated\n";' </dev/null || true
  cat $B/wp-config.php > $D/wp-config.php; cat $B/.htaccess > $D/.htaccess
  rm -rf $D/wp-content/plugins/wp-rocket $D/wp-content/cache/wp-rocket $D/wp-content/wp-rocket-config
  rm -f $D/wp-content/mu-plugins/jongo-wp-rocket-page-cache-only.php
  [ -f $B/wp-rocket-before.tgz ] && tar -C $D/wp-content/plugins -xzf $B/wp-rocket-before.tgz
  [ -f $B/advanced-cache.php ] && cp -a $B/advanced-cache.php $D/wp-content/ || rm -f $D/wp-content/advanced-cache.php
  docker exec -i -u www-data $C php -r '$_SERVER["HTTP_HOST"]="localhost"; define("WP_USE_THEMES",false); require "/var/www/html/wp-load.php"; $b=json_decode(file_get_contents("php://stdin"),true); update_option("active_plugins",$b["active_plugins"]); if($b["wp_rocket_settings"]===null) delete_option("wp_rocket_settings"); else update_option("wp_rocket_settings",$b["wp_rocket_settings"]); echo "options restored\n";' < $B/options-before.json
  docker exec $C apache2ctl -k graceful </dev/null; echo "rolled back $C from $B"; exit 0
fi

C=$1; UUID=${C#wordpress-}; D=/var/lib/docker/volumes/${UUID}_wordpress-files/_data
[ -f $D/wp-config.php ] || { echo "no docroot for $C"; exit 1; }
TS=$(date -u +%Y%m%d%H%M%S); B=/root/wordpress-perf-backups/$C-rocket-$TS; mkdir -p -m 700 $B
echo $C > $B/container; echo $D > $B/docroot

# 1. Package integrity
( cd $PKG && grep ' wp-rocket-3.24.zip$' SHA256SUMS | sha256sum -c --quiet ) || { echo "wp-rocket zip checksum FAILED"; exit 1; }

# 2. Backups (options file contains the licence key: root-only)
cp -a $D/wp-config.php $D/.htaccess $B/
[ -f $D/wp-content/advanced-cache.php ] && cp -a $D/wp-content/advanced-cache.php $B/ || true
[ -d $D/wp-content/plugins/wp-rocket ] && tar -C $D/wp-content/plugins -czf $B/wp-rocket-before.tgz wp-rocket || true
docker exec -u www-data $C php -r '$_SERVER["HTTP_HOST"]="localhost"; define("WP_USE_THEMES",false); require "/var/www/html/wp-load.php"; $s=get_option("wp_rocket_settings",null); echo json_encode(["active_plugins"=>get_option("active_plugins"),"wp_rocket_settings"=>$s===false?null:$s]);' </dev/null > $B/options-before.json
chmod -R go-rwx $B

# 3. Install verified 3.24 (old copy, if any, is in the backup tarball)
python3 -m zipfile -e $PKG/wp-rocket-3.24.zip $B/new >/dev/null
[ -f $B/new/wp-rocket/wp-rocket.php ] || { echo "bad package layout"; exit 1; }
rm -rf $D/wp-content/plugins/wp-rocket.jongo-new
cp -a $B/new/wp-rocket $D/wp-content/plugins/wp-rocket.jongo-new; chown -R 33:33 $D/wp-content/plugins/wp-rocket.jongo-new
rm -rf $D/wp-content/plugins/wp-rocket; mv $D/wp-content/plugins/wp-rocket.jongo-new $D/wp-content/plugins/wp-rocket
rm -rf $B/new

# 4. Licence for sites without their own key (passed by file, never printed)
LIC=""
HAS_KEY=$(docker exec -u www-data $C php -r '$_SERVER["HTTP_HOST"]="localhost"; define("WP_USE_THEMES",false); require "/var/www/html/wp-load.php"; $o=get_option("wp_rocket_settings")?:[]; echo empty($o["consumer_key"])?"no":"yes";' </dev/null | tail -1)
if [ "$HAS_KEY" = no ]; then
  LIC=/tmp/jongo-rocket-lic-$TS.json
  docker exec -u www-data $LIC_SRC php -r '$_SERVER["HTTP_HOST"]="localhost"; define("WP_USE_THEMES",false); require "/var/www/html/wp-load.php"; $o=get_option("wp_rocket_settings"); echo json_encode(["consumer_key"=>$o["consumer_key"],"consumer_email"=>$o["consumer_email"],"secret_key"=>$o["secret_key"]]);' </dev/null | tail -1 > $B/lic.json
  chmod 600 $B/lic.json
  docker cp $B/lic.json $C:$LIC; docker exec $C sh -c "chown 33:33 $LIC && chmod 600 $LIC" </dev/null; rm -f $B/lic.json
fi

# 4b. Sites with existing settings: switch optimisations off BEFORE activation. Activation queues preload
#     jobs whose admin-ajax request can run rocket_upgrader concurrently and save its own (old) snapshot of
#     the settings, which would undo a change made after activation.
docker exec -i -u www-data $C php < $DIR/wordpress-rocket-flags-off.php 2>&1 | grep -v -i deprecated

# 5. Activate (process 1), then upgrade/first-install + page-cache-only settings (process 2)
docker exec -i -u www-data $C php <<'PHP'
<?php
$_SERVER['HTTP_HOST']='localhost'; define('WP_USE_THEMES', false); require '/var/www/html/wp-load.php';
require_once ABSPATH . 'wp-admin/includes/plugin.php';
$r = activate_plugin('wp-rocket/wp-rocket.php');
echo is_wp_error($r) ? 'ACTIVATE ERROR: ' . $r->get_error_message() . "\n" : "activated\n";
PHP
docker exec -i -u www-data -e LIC=$LIC $C php <<'PHP'
<?php
$_SERVER['HTTP_HOST']='localhost'; define('WP_USE_THEMES', false); require '/var/www/html/wp-load.php';
if (!function_exists('rocket_upgrader')) require_once WP_ROCKET_ADMIN_PATH . 'upgrader.php';
rocket_upgrader();
$o = get_option('wp_rocket_settings');
$lic = getenv('LIC');
if ($lic && is_readable($lic)) { $o = array_merge($o, json_decode(file_get_contents($lic), true)); unlink($lic); echo "licence copied\n"; }
// Page cache only: every front-end optimisation off until visual QA on staging (docs/wordpress-performance.md).
$off = ['minify_css','minify_js','minify_concatenate_css','minify_concatenate_js','minify_google_fonts','defer_all_js','delay_js',
        'remove_unused_css','async_css','async_css_mobile','optimize_css_delivery','lazyload','lazyload_iframes','lazyload_youtube',
        'lazyload_css_bg_img','image_dimensions','emoji','embeds','preload_links','auto_preload_fonts','host_fonts_locally','cdn'];
foreach ($off as $k) if (array_key_exists($k, $o)) $o[$k] = 0;
$o['cache_mobile'] = 1; $o['do_caching_mobile_files'] = 1; $o['cache_logged_user'] = 0; $o['cache_ssl'] = 1; $o['manual_preload'] = 1;
update_option('wp_rocket_settings', $o);
rocket_generate_config_file();
flush_rocket_htaccess();
rocket_clean_domain();
echo "settings applied, version=", get_rocket_option('version'), " valid_key=", var_export(rocket_valid_key(), true), "\n";
PHP
docker exec $C sh -c 'rm -f /tmp/jongo-rocket-lic-*.json' </dev/null
# Fresh process so WP Rocket re-reads options; sets WP_CACHE, .htaccess, config, advanced-cache.
docker exec -i -u www-data $C php < $DIR/wordpress-rocket-finalize.php 2>&1 | grep -v -i deprecated

# Beacon-driven optimisations (critical images, lazy rendering, preconnect) have no setting: keep them off.
mkdir -p $D/wp-content/mu-plugins
install -o root -g root -m 644 $DIR/jongo-wp-rocket-page-cache-only.php $D/wp-content/mu-plugins/

# 6. Verify files and reload Apache (picks up .htaccess + clears OPcache)
docker exec $C apache2ctl -k graceful </dev/null; sleep 2
echo "WP_CACHE: $(grep -c "define( *'WP_CACHE', *true" $D/wp-config.php)  advanced-cache: $(grep -c WP_ROCKET_ADVANCED_CACHE $D/wp-content/advanced-cache.php 2>/dev/null)  htaccess: $(grep -c 'BEGIN WP Rocket' $D/.htaccess)  config: $(ls $D/wp-content/wp-rocket-config/ | tr '\n' ' ')"
echo "backup: $B"
