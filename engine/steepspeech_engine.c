/*
 * steepspeech-engine: Native C wrapper around tinyasr for SteepSpeech.
 *
 * Modes:
 *   --server <sock_path>   Persistent Unix-socket daemon keeping the model warm in RAM.
 *   --stream               Read 16 kHz mono s16le PCM from stdin, emit JSON lines to stdout.
 *   --file-stdin           Transcribe 16 kHz mono s16le PCM from stdin using tinyasr_file_*.
 *   --list-langs           Load model and print supported languages as JSON, then exit.
 *
 * Common options:
 *   --model <path.tzf>     Path to uncompressed .tzf model (required)
 *   --vad <silero.onnx>    Path to silero_vad.onnx (required)
 *   --para <tinypar.tpar>  Optional path to uncompressed tinypar.tpar
 *   --lang <code>          Default language code (e.g. en, hi, es)
 *   --threads <n>          Worker threads (default: 4)
 *   --beam <n>             Beam width for full-context pass (default: 4, 1=greedy)
 */

#define _POSIX_C_SOURCE 200809L

#include <errno.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include "tinyasr.h"

static volatile sig_atomic_t g_stop = 0;

static void on_signal(int sig) {
    (void)sig;
    g_stop = 1;
}

static ssize_t read_all(int fd, void *buf, size_t n) {
    size_t got = 0;
    uint8_t *p = (uint8_t *)buf;
    while (got < n) {
        ssize_t r = read(fd, p + got, n - got);
        if (r == 0) return (ssize_t)got;
        if (r < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        got += (size_t)r;
    }
    return (ssize_t)got;
}

static int write_all(int fd, const void *buf, size_t n) {
    size_t sent = 0;
    const uint8_t *p = (const uint8_t *)buf;
    while (sent < n) {
        ssize_t w = write(fd, p + sent, n - sent);
        if (w < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        sent += (size_t)w;
    }
    return 0;
}

static int write_str(int fd, const char *s) {
    return write_all(fd, s, strlen(s));
}

static int read_line_fd(int fd, char *buf, size_t cap) {
    size_t len = 0;
    while (len + 1 < cap) {
        char c;
        ssize_t r = read(fd, &c, 1);
        if (r == 0) return len == 0 ? 0 : (int)len;
        if (r < 0) {
            if (errno == EINTR) {
                if (g_stop) return -2;
                continue;
            }
            return -1;
        }
        if (c == '\n') break;
        if (c != '\r') buf[len++] = c;
    }
    buf[len] = '\0';
    return (int)len + (len == 0 ? 1 : 0);
}

static void json_escape_write(int fd, const char *s) {
    write_str(fd, "\"");
    for (const unsigned char *p = (const unsigned char *)s; p && *p; p++) {
        switch (*p) {
            case '"':  write_str(fd, "\\\""); break;
            case '\\': write_str(fd, "\\\\"); break;
            case '\n': write_str(fd, "\\n");  break;
            case '\r': write_str(fd, "\\r");  break;
            case '\t': write_str(fd, "\\t");  break;
            default:
                if (*p < 0x20) {
                    char esc[8];
                    snprintf(esc, sizeof esc, "\\u%04x", *p);
                    write_str(fd, esc);
                } else {
                    write_all(fd, p, 1);
                }
        }
    }
    write_str(fd, "\"");
}

static void send_error(int fd, const char *msg) {
    write_str(fd, "{\"event\":\"error\",\"message\":");
    json_escape_write(fd, msg ? msg : "unknown error");
    write_str(fd, "}\n");
}

static void send_langs_json(int fd, const tinyasr_models *m, const char *model_path) {
    uint32_t n = tinyasr_lang_count(m);
    write_str(fd, "{\"event\":\"ready\",\"version\":");
    char num[32];
    snprintf(num, sizeof num, "%u", tinyasr_version());
    write_str(fd, num);
    write_str(fd, ",\"chunk_ms\":");
    snprintf(num, sizeof num, "%u", tinyasr_chunk_ms(m));
    write_str(fd, num);
    write_str(fd, ",\"model\":");
    json_escape_write(fd, model_path ? model_path : "");
    write_str(fd, ",\"langs\":[");
    for (uint32_t i = 0; i < n; i++) {
        if (i > 0) write_str(fd, ",");
        json_escape_write(fd, tinyasr_lang(m, i));
    }
    write_str(fd, "]}\n");
}

static void s16_to_f32(const int16_t *in, float *out, size_t n) {
    const float scale = 1.0f / 32768.0f;
    for (size_t i = 0; i < n; i++) {
        out[i] = (float)in[i] * scale;
    }
}

static tinyasr_models *load_models(const char *model_path, const char *vad_path,
                                   const char *para_path, uint32_t threads,
                                   char *err, size_t err_len) {
    tinyasr_models *m = tinyasr_load_file(model_path, vad_path, err, err_len);
    if (!m) return NULL;
    if (para_path && para_path[0] != '\0') {
        char perr[256] = {0};
        if (!tinyasr_set_para_file(m, para_path, perr, sizeof perr)) {
            fprintf(stderr, "steepspeech-engine: warning: paragraph model failed: %s\n", perr);
        }
    }
    if (threads > 0) {
        tinyasr_set_threads(m, threads);
    }
    return m;
}

static void send_events(int fd, const char *ev_json, const char *event_name) {
    if (!ev_json || ev_json[0] == '\0' || strcmp(ev_json, "[]") == 0) return;
    write_str(fd, "{\"event\":\"");
    write_str(fd, event_name);
    write_str(fd, "\",\"data\":");
    write_str(fd, ev_json);
    write_str(fd, "}\n");
}

static int run_stream_fd(tinyasr_models *m, const char *lang, uint32_t beam, int in_fd, int out_fd) {
    char err[512] = {0};
    tinyasr_session *s = tinyasr_session_new(m, lang, NULL, beam, 0, err, sizeof err);
    if (!s) {
        send_error(out_fd, err);
        return 1;
    }
    write_str(out_fd, "{\"event\":\"session_started\",\"lang\":");
    json_escape_write(out_fd, tinyasr_session_lang(s));
    write_str(out_fd, "}\n");

    const size_t chunk_samples = 1600; /* 100 ms @ 16 kHz */
    int16_t raw[1600];
    float pcm[1600];
    while (!g_stop) {
        ssize_t got = read_all(in_fd, raw, chunk_samples * sizeof(int16_t));
        if (got < 0) break;
        size_t ns = (size_t)got / sizeof(int16_t);
        if (ns > 0) {
            s16_to_f32(raw, pcm, ns);
            const char *ev = tinyasr_session_push(s, pcm, ns);
            send_events(out_fd, ev, "events");
        }
        if ((size_t)got < chunk_samples * sizeof(int16_t)) break;
    }

    const char *fin = tinyasr_session_finish(s);
    send_events(out_fd, fin, "final_events");
    tinyasr_session_free(s);
    write_str(out_fd, "{\"event\":\"done\"}\n");
    return 0;
}

static int run_file_fd(tinyasr_models *m, const char *lang, uint32_t beam, int in_fd, int out_fd) {
    char err[512] = {0};
    tinyasr_file *f = tinyasr_file_new(m, lang, beam, err, sizeof err);
    if (!f) {
        send_error(out_fd, err);
        return 1;
    }
    write_str(out_fd, "{\"event\":\"file_started\",\"lang\":");
    json_escape_write(out_fd, tinyasr_file_lang(f));
    write_str(out_fd, "}\n");

    const size_t chunk_samples = 4000; /* 250 ms @ 16 kHz */
    int16_t raw[4000];
    float pcm[4000];
    while (!g_stop) {
        ssize_t got = read_all(in_fd, raw, chunk_samples * sizeof(int16_t));
        if (got < 0) break;
        size_t ns = (size_t)got / sizeof(int16_t);
        if (ns > 0) {
            s16_to_f32(raw, pcm, ns);
            tinyasr_file_push(f, pcm, ns);
            const char *words;
            while ((words = tinyasr_file_next(f)) != NULL) {
                send_events(out_fd, words, "words");
            }
        }
        if ((size_t)got < chunk_samples * sizeof(int16_t)) break;
    }

    tinyasr_file_finish(f);
    const char *words;
    while ((words = tinyasr_file_next(f)) != NULL) {
        send_events(out_fd, words, "words");
    }
    tinyasr_file_free(f);
    write_str(out_fd, "{\"event\":\"done\"}\n");
    return 0;
}

/*
 * Server protocol (line-delimited commands over Unix socket):
 *   PING
 *   INFO
 *   SESSION_START <lang> [beam]
 *   AUDIO <byte_len>          (followed immediately by <byte_len> raw s16le bytes)
 *   SESSION_FINISH
 *   FILE_START <lang> [beam]
 *   FILE_AUDIO <byte_len>     (followed immediately by <byte_len> raw s16le bytes)
 *   FILE_FINISH
 *   RELOAD <model>|<vad>|<para>
 *   QUIT
 */
static int handle_client(int cfd, tinyasr_models **pm, char *model_path, size_t model_path_cap,
                         uint32_t threads, uint32_t default_beam) {
    char line[2048];
    tinyasr_session *sess = NULL;
    tinyasr_file *file = NULL;
    uint8_t *raw_buf = NULL;
    float *pcm_buf = NULL;
    size_t buf_cap_samples = 0;

    int keep_server = 1;
    while (!g_stop) {
        int r = read_line_fd(cfd, line, sizeof line);
        if (r <= 0) break;
        if (line[0] == '\0') continue;

        if (strcmp(line, "PING") == 0) {
            write_str(cfd, "{\"event\":\"pong\"}\n");
        } else if (strcmp(line, "INFO") == 0) {
            send_langs_json(cfd, *pm, model_path);
        } else if (strcmp(line, "QUIT") == 0) {
            write_str(cfd, "{\"event\":\"bye\"}\n");
            keep_server = 0;
            break;
        } else if (strncmp(line, "SESSION_START ", 14) == 0) {
            if (sess) { tinyasr_session_free(sess); sess = NULL; }
            if (file) { tinyasr_file_free(file); file = NULL; }
            char lang[64] = {0};
            uint32_t beam = default_beam;
            sscanf(line + 14, "%63s %u", lang, &beam);
            char err[512] = {0};
            sess = tinyasr_session_new(*pm, lang, NULL, beam, 0, err, sizeof err);
            if (!sess) {
                send_error(cfd, err);
            } else {
                write_str(cfd, "{\"event\":\"session_started\",\"lang\":");
                json_escape_write(cfd, tinyasr_session_lang(sess));
                write_str(cfd, "}\n");
            }
        } else if (strncmp(line, "FILE_START ", 11) == 0) {
            if (sess) { tinyasr_session_free(sess); sess = NULL; }
            if (file) { tinyasr_file_free(file); file = NULL; }
            char lang[64] = {0};
            uint32_t beam = default_beam;
            sscanf(line + 11, "%63s %u", lang, &beam);
            char err[512] = {0};
            file = tinyasr_file_new(*pm, lang, beam, err, sizeof err);
            if (!file) {
                send_error(cfd, err);
            } else {
                write_str(cfd, "{\"event\":\"file_started\",\"lang\":");
                json_escape_write(cfd, tinyasr_file_lang(file));
                write_str(cfd, "}\n");
            }
        } else if (strncmp(line, "AUDIO ", 6) == 0 || strncmp(line, "FILE_AUDIO ", 11) == 0) {
            int is_file = (line[0] == 'F');
            unsigned long nbytes = strtoul(line + (is_file ? 11 : 6), NULL, 10);
            if (nbytes == 0 || nbytes > 16UL * 1024UL * 1024UL) {
                send_error(cfd, "invalid audio chunk size");
                continue;
            }
            size_t ns = nbytes / sizeof(int16_t);
            if (ns > buf_cap_samples) {
                uint8_t *nr = (uint8_t *)realloc(raw_buf, nbytes);
                float *np = (float *)realloc(pcm_buf, ns * sizeof(float));
                if (!nr || !np) {
                    send_error(cfd, "out of memory");
                    if (nr) raw_buf = nr;
                    if (np) pcm_buf = np;
                    break;
                }
                raw_buf = nr;
                pcm_buf = np;
                buf_cap_samples = ns;
            }
            ssize_t got = read_all(cfd, raw_buf, nbytes);
            if (got < (ssize_t)nbytes) break;
            if (ns > 0) {
                s16_to_f32((const int16_t *)raw_buf, pcm_buf, ns);
                if (is_file && file) {
                    tinyasr_file_push(file, pcm_buf, ns);
                    const char *words;
                    while ((words = tinyasr_file_next(file)) != NULL) {
                        send_events(cfd, words, "words");
                    }
                } else if (!is_file && sess) {
                    const char *ev = tinyasr_session_push(sess, pcm_buf, ns);
                    send_events(cfd, ev, "events");
                }
            }
            write_str(cfd, "{\"event\":\"ack\"}\n");
        } else if (strcmp(line, "SESSION_FINISH") == 0) {
            if (!sess) {
                send_error(cfd, "no active session");
                continue;
            }
            const char *fin = tinyasr_session_finish(sess);
            send_events(cfd, fin, "final_events");
            tinyasr_session_free(sess);
            sess = NULL;
            write_str(cfd, "{\"event\":\"done\"}\n");
        } else if (strcmp(line, "FILE_FINISH") == 0) {
            if (!file) {
                send_error(cfd, "no active file job");
                continue;
            }
            tinyasr_file_finish(file);
            const char *words;
            while ((words = tinyasr_file_next(file)) != NULL) {
                send_events(cfd, words, "words");
            }
            tinyasr_file_free(file);
            file = NULL;
            write_str(cfd, "{\"event\":\"done\"}\n");
        } else if (strncmp(line, "RELOAD ", 7) == 0) {
            if (sess) { tinyasr_session_free(sess); sess = NULL; }
            if (file) { tinyasr_file_free(file); file = NULL; }
            char spec[1536];
            strncpy(spec, line + 7, sizeof spec - 1);
            spec[sizeof spec - 1] = '\0';
            char *p_model = spec;
            char *p_vad = strchr(p_model, '|');
            char *p_para = NULL;
            if (p_vad) {
                *p_vad++ = '\0';
                p_para = strchr(p_vad, '|');
                if (p_para) *p_para++ = '\0';
            }
            if (!p_vad || !p_model[0] || !p_vad[0]) {
                send_error(cfd, "RELOAD expects model|vad|para");
                continue;
            }
            char err[512] = {0};
            tinyasr_models *nm = load_models(p_model, p_vad, p_para, threads, err, sizeof err);
            if (!nm) {
                send_error(cfd, err);
                continue;
            }
            tinyasr_free(*pm);
            *pm = nm;
            strncpy(model_path, p_model, model_path_cap - 1);
            model_path[model_path_cap - 1] = '\0';
            send_langs_json(cfd, *pm, model_path);
        } else {
            send_error(cfd, "unknown command");
        }
    }

    if (sess) tinyasr_session_free(sess);
    if (file) tinyasr_file_free(file);
    free(raw_buf);
    free(pcm_buf);
    return keep_server;
}

static int run_server(tinyasr_models **pm, char *model_path, size_t model_path_cap,
                      const char *sock_path, uint32_t threads, uint32_t beam) {
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof addr);
    if (strlen(sock_path) >= sizeof addr.sun_path) {
        fprintf(stderr, "steepspeech-engine: socket path too long\n");
        return 1;
    }
    unlink(sock_path);
    int srv = socket(AF_UNIX, SOCK_STREAM, 0);
    if (srv < 0) {
        perror("socket");
        return 1;
    }
    addr.sun_family = AF_UNIX;
    strncpy(addr.sun_path, sock_path, sizeof addr.sun_path - 1);
    if (bind(srv, (struct sockaddr *)&addr, sizeof addr) < 0) {
        perror("bind");
        close(srv);
        return 1;
    }
    if (listen(srv, 4) < 0) {
        perror("listen");
        close(srv);
        unlink(sock_path);
        return 1;
    }

    send_langs_json(STDOUT_FILENO, *pm, model_path);

    int running = 1;
    while (running && !g_stop) {
        int cfd = accept(srv, NULL, NULL);
        if (cfd < 0) {
            if (errno == EINTR) continue;
            perror("accept");
            break;
        }
        running = handle_client(cfd, pm, model_path, model_path_cap, threads, beam);
        close(cfd);
    }

    close(srv);
    unlink(sock_path);
    return 0;
}

static void usage(const char *prog) {
    fprintf(stderr,
        "Usage: %s --model <path.tzf> --vad <silero_vad.onnx> [options]\n"
        "  --para <tinypar.tpar>   Optional paragraph formatter model\n"
        "  --lang <code>           Language code (default: first model language)\n"
        "  --threads <n>           Worker threads (default: 4)\n"
        "  --beam <n>              Beam width (default: 4; 1=greedy)\n"
        "  --server <sock>         Run persistent Unix-socket server\n"
        "  --stream                Stream s16le 16kHz mono PCM from stdin\n"
        "  --file-stdin            Transcribe s16le 16kHz mono PCM from stdin (file mode)\n"
        "  --list-langs            Print model info & languages and exit\n",
        prog);
}

int main(int argc, char **argv) {
    const char *model_arg = NULL;
    const char *vad_path = NULL;
    const char *para_path = NULL;
    const char *lang = NULL;
    const char *sock_path = NULL;
    uint32_t threads = 4;
    uint32_t beam = 4;
    int mode = 0; /* 0=none, 1=list, 2=stream, 3=file, 4=server */

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--model") == 0 && i + 1 < argc) model_arg = argv[++i];
        else if (strcmp(argv[i], "--vad") == 0 && i + 1 < argc) vad_path = argv[++i];
        else if (strcmp(argv[i], "--para") == 0 && i + 1 < argc) para_path = argv[++i];
        else if (strcmp(argv[i], "--lang") == 0 && i + 1 < argc) lang = argv[++i];
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = (uint32_t)atoi(argv[++i]);
        else if (strcmp(argv[i], "--beam") == 0 && i + 1 < argc) beam = (uint32_t)atoi(argv[++i]);
        else if (strcmp(argv[i], "--server") == 0 && i + 1 < argc) { sock_path = argv[++i]; mode = 4; }
        else if (strcmp(argv[i], "--stream") == 0) mode = 2;
        else if (strcmp(argv[i], "--file-stdin") == 0) mode = 3;
        else if (strcmp(argv[i], "--list-langs") == 0) mode = 1;
        else if (strcmp(argv[i], "-h") == 0 || strcmp(argv[i], "--help") == 0) { usage(argv[0]); return 0; }
        else { fprintf(stderr, "Unknown argument: %s\n", argv[i]); usage(argv[0]); return 1; }
    }

    if (!model_arg || !vad_path || mode == 0) {
        usage(argv[0]);
        return 1;
    }

    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    signal(SIGPIPE, SIG_IGN);

    char model_path[1024];
    strncpy(model_path, model_arg, sizeof model_path - 1);
    model_path[sizeof model_path - 1] = '\0';

    char err[512] = {0};
    tinyasr_models *m = load_models(model_path, vad_path, para_path, threads, err, sizeof err);
    if (!m) {
        send_error(STDERR_FILENO, err);
        return 1;
    }

    if (!lang || !lang[0]) {
        lang = tinyasr_lang(m, 0);
    }

    int rc = 0;
    if (mode == 1) {
        send_langs_json(STDOUT_FILENO, m, model_path);
    } else if (mode == 2) {
        rc = run_stream_fd(m, lang, beam, STDIN_FILENO, STDOUT_FILENO);
    } else if (mode == 3) {
        rc = run_file_fd(m, lang, beam, STDIN_FILENO, STDOUT_FILENO);
    } else if (mode == 4) {
        rc = run_server(&m, model_path, sizeof model_path, sock_path, threads, beam);
    }

    tinyasr_free(m);
    return rc;
}
