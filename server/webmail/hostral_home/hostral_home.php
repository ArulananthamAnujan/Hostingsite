<?php

/**
 * Hostral Mail: which server a mailbox lives on.
 *
 * Mailboxes bought on their own are on the mail platform, the webmail's normal
 * server. Mailboxes that come with a website are on that website's server.
 * Hostral's own service writes down which domain is where (hosttools.py,
 * write_mail_map) and this reads it at sign-in, so people only ever type their
 * address and password.
 *
 * The list holds domains and server names. It holds no passwords.
 */
class hostral_home extends rcube_plugin
{
    private $list;
    private $fresh = false;

    #[\Override]
    public function init()
    {
        $this->add_hook('startup', [$this, 'startup']);
        $this->add_hook('authenticate', [$this, 'authenticate']);
        $this->add_hook('smtp_connect', [$this, 'smtp_connect']);
    }

    /** The website server for this address, or null when it is on the mail platform. */
    private function home($address)
    {
        if ($this->list === null) {
            $file = rcube::get_instance()->config->get('hostral_home_list', '/var/roundcube/home/domains.json');
            $read = @file_get_contents($file);
            $this->list = $read ? (json_decode($read, true) ?: []) : [];
            $this->fresh = $read && time() - (int) @filemtime($file) < 120;
        }

        $address = strtolower(trim((string) $address));
        $domain = substr((string) strrchr($address, '@'), 1);

        if ($domain === '' || in_array($address, $this->list['platform'] ?? [], true)) {
            return null;
        }

        $server = $this->list['domains'][$domain] ?? null;

        return is_string($server) && preg_match('/^[a-z0-9.-]{4,200}$/', $server) ? $server : null;
    }

    public function authenticate($args)
    {
        if (!($server = $this->home($args['user'] ?? ''))) {
            return $args;
        }

        $relay = (string) rcube::get_instance()->config->get('hostral_relay', '');
        $port = (int) ($this->list['ports'][$server] ?? 0);

        // The relay notices a new server within a few seconds, so give it a
        // moment then. At any other time a silent relay means it cannot reach
        // that server, and we go there ourselves.
        if ($relay !== '' && $port) {
            $tries = $this->fresh ? 16 : 1;
            for ($i = 0; $i < $tries; $i++) {
                if ($i) {
                    usleep(500000);
                }
                if ($open = @fsockopen($relay, $port, $no, $why, 1)) {
                    fclose($open);
                    $args['host'] = $relay . ':' . $port;
                    return $args;
                }
            }
        }

        $args['host'] = 'ssl://' . $server . ':993';

        return $args;
    }

    public function smtp_connect($args)
    {
        if ($server = $this->home($_SESSION['username'] ?? '')) {
            $args['smtp_host'] = sprintf(rcube::get_instance()->config->get('hostral_home_smtp', 'ssl://%s:465'), $server);
        }

        return $args;
    }

    /**
     * "Open mail" in the Hostral dashboard names the address it is for. When
     * someone is already signed in to a different one, ask before switching:
     * they may be in the middle of writing something.
     */
    public function startup($args)
    {
        $want = trim((string) rcube_utils::get_input_string('_user', rcube_utils::INPUT_GET));
        $now = (string) ($_SESSION['username'] ?? '');

        if ($want === '' || $now === '' || empty($_SESSION['user_id']) || $args['task'] === 'logout' || $args['task'] === 'login'
            || ($_SERVER['REQUEST_METHOD'] ?? '') !== 'GET' || strcasecmp($want, $now) === 0 || !filter_var($want, FILTER_VALIDATE_EMAIL)
        ) {
            return $args;
        }

        $rcmail = rcmail::get_instance();
        $swap = './?' . http_build_query(['_task' => 'logout', '_token' => $rcmail->get_request_token(), '_user' => $want]);
        $e = static function ($text) { return htmlspecialchars($text, ENT_QUOTES, 'UTF-8'); };

        header('Content-Type: text/html; charset=UTF-8');
        header('Cache-Control: no-store');
        echo str_replace(['{now}', '{want}', '{swap}'], [$e($now), $e($want), $e($swap)], file_get_contents(__DIR__ . '/switch.html'));
        exit;
    }
}
