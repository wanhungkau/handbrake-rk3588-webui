// HandBrake RK3588 WebUI - Frontend Application (Vue 3)
(function () {
  const { createApp, reactive, ref, computed, watch, onMounted, nextTick } = Vue;

  function clone(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function defaultProfile() {
    return {
      base_preset: '',
      format: 'mp4',
      video: {
        encoder: 'h265_rkmpp',
        rc: 'bitrate',
        quality: 26,
        bitrate: 18000,
        encoder_preset: '',
        encoder_profile: '',
        encoder_level: '',
        encoder_tune: '',
        encopts: '',
        framerate: '',
        fr_mode: '',
        hw_decode: 'rkmpp',
        multi_pass: false,
      },
      picture: { max_width: 0, max_height: 0, crop_mode: 'none' },
      filters: {
        deinterlace: 'off', denoise: 'off', deblock: 'off', sharpen: 'off', rotate: '', grayscale: false,
      },
      audio: {
        select: 'all', tracks: '', lang_list: '', encoder: 'copy',
        fallback: 'av_aac', bitrate: 0, mixdown: '',
      },
      subtitle: {
        select: 'all', tracks: '', lang_list: '', burn: false, default: false,
      },
      container: { optimize: 'on', markers: '', keep_metadata: 'on' },
      extra_args: '',
    };
  }

  function defaultOutput(outDir) {
    return {
      same_as_source: false,
      output_dir: outDir || '/output',
      keep_structure: true,
      name_template: '{name}',
      conflict: 'rename',
      source_action: 'keep',
      move_dir: '',
    };
  }

  function formatBytes(n) {
    const val = Number(n || 0);
    if (!val || val <= 0) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let x = val, i = 0;
    while (x >= 1024 && i < units.length - 1) { x /= 1024; i++; }
    return (i === 0 ? x.toFixed(0) : x.toFixed(x >= 100 ? 0 : 1)) + ' ' + units[i];
  }

  function formatDuration(sec) {
    const s = Math.max(0, Math.round(Number(sec || 0)));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    if (h > 0) return `${h}h ${String(m).padStart(2, '0')}m ${String(r).padStart(2, '0')}s`;
    if (m > 0) return `${m}m ${String(r).padStart(2, '0')}s`;
    return `${r}s`;
  }

  function formatTime(ts) {
    if (!ts) return '—';
    const d = new Date(ts * 1000);
    const pad = (x) => String(x).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  }

  function basename(p) {
    if (!p) return '';
    const parts = String(p).split(/[\\/]/).filter(Boolean);
    return parts.length ? parts[parts.length - 1] : p;
  }

  function formatCodec(c) {
    if (!c) return '';
    const map = {
      hevc: 'HEVC / H.265',
      h265_rkmpp: 'H.265 (RKMPP)',
      h264: 'H.264',
      h264_rkmpp: 'H.264 (RKMPP)',
      mjpeg_rkmpp: 'MJPEG (RKMPP)',
      av1: 'AV1',
      vp9: 'VP9',
      vp8: 'VP8',
      mpeg4: 'MPEG-4',
      mpeg2video: 'MPEG-2',
      prores: 'ProRes',
    };
    return map[String(c).toLowerCase()] || String(c).toUpperCase();
  }

  function formatFps(fps) {
    const n = Number(fps || 0);
    if (!n) return '';
    return (Math.abs(n - Math.round(n)) < 0.01 ? String(Math.round(n)) : n.toFixed(2).replace(/0$/, '')) + ' fps';
  }

  // =========================================================================
  // Reusable Output Settings Component
  // =========================================================================
  const TPL_VARS = [
    { token: '{name}', key: 'tpl_var_name' },
    { token: '{parent}', key: 'tpl_var_parent' },
    { token: '{date}', key: 'tpl_var_date' },
    { token: '{time}', key: 'tpl_var_time' },
    { token: '{encoder}', key: 'tpl_var_encoder' },
    { token: '{profile}', key: 'tpl_var_profile' },
  ];

  const OutputEditor = {
    props: ['modelValue', 't'],
    emits: ['pick-dir'],
    setup(props) {
      const tplInput = ref(null);
      function insertVar(token) {
        const cur = props.modelValue.name_template || '';
        const el = tplInput.value;
        if (el && typeof el.selectionStart === 'number') {
          const s = el.selectionStart;
          const e = el.selectionEnd;
          props.modelValue.name_template = cur.slice(0, s) + token + cur.slice(e);
          nextTick(() => {
            el.focus();
            el.setSelectionRange(s + token.length, s + token.length);
          });
        } else {
          props.modelValue.name_template = cur + token;
        }
      }
      return { tplInput, TPL_VARS, insertVar };
    },
    template: `
      <div class="form-grid" v-if="modelValue">
        <div class="field col-span-2">
          <label>{{ t('output_location') }}</label>
          <div class="btn-row" style="margin-bottom:4px">
            <label class="check-inline">
              <input type="radio" :checked="!modelValue.same_as_source" @change="modelValue.same_as_source = false">
              {{ t('to_dir') }}
            </label>
            <label class="check-inline" style="margin-left:12px">
              <input type="radio" :checked="!!modelValue.same_as_source" @change="modelValue.same_as_source = true">
              {{ t('same_as_source') }}
            </label>
          </div>
          <div class="input-group" v-if="!modelValue.same_as_source">
            <input type="text" v-model="modelValue.output_dir" placeholder="/output">
            <button type="button" class="btn" @click="$emit('pick-dir', 'output_dir')">{{ t('browse') }}</button>
          </div>
          <label class="check-inline" v-if="!modelValue.same_as_source" style="margin-top:6px">
            <input type="checkbox" v-model="modelValue.keep_structure">
            {{ t('keep_structure') }}
          </label>
        </div>

        <div class="field col-span-2">
          <label>{{ t('name_template') }}</label>
          <input ref="tplInput" type="text" v-model="modelValue.name_template" placeholder="{name}">
          <div class="hint" style="margin-top:2px">{{ t('tpl_click_hint') }}</div>
          <div class="tpl-chips">
            <button type="button" class="tpl-chip" v-for="v in TPL_VARS" :key="v.token" @click="insertVar(v.token)">
              <code>{{ v.token }}</code>
              <span>{{ t(v.key) }}</span>
            </button>
          </div>
        </div>

        <div class="field">
          <label>{{ t('conflict') }}</label>
          <select v-model="modelValue.conflict">
            <option value="rename">{{ t('conflict_rename') }}</option>
            <option value="overwrite">{{ t('conflict_overwrite') }}</option>
            <option value="skip">{{ t('conflict_skip') }}</option>
          </select>
        </div>

        <div class="field">
          <label>{{ t('source_action') }}</label>
          <select v-model="modelValue.source_action">
            <option value="keep">{{ t('sa_keep') }}</option>
            <option value="move">{{ t('sa_move') }}</option>
            <option value="delete">{{ t('sa_delete') }}</option>
          </select>
        </div>

        <div class="field col-span-2" v-if="modelValue.source_action === 'move'">
          <label>{{ t('move_dir') }}</label>
          <div class="input-group">
            <input type="text" v-model="modelValue.move_dir" placeholder="/storage/archive">
            <button type="button" class="btn" @click="$emit('pick-dir', 'move_dir')">{{ t('browse') }}</button>
          </div>
        </div>
      </div>
    `,
  };

  // =========================================================================
  // Reusable Profile Parameter Editor Component
  // =========================================================================
  const RKMPP_ENCOPT_PRESETS = [
    { key: 'encopt_avbr_4k', value: 'rc_mode=AVBR:maxrate=28M:minrate=4M:bufsize=56M', mode: 'replace' },
    { key: 'encopt_vbr_4k', value: 'rc_mode=VBR:maxrate=28M:minrate=4M:bufsize=56M', mode: 'replace' },
    { key: 'encopt_avbr_1080p', value: 'rc_mode=AVBR:maxrate=14M:minrate=2M:bufsize=28M', mode: 'replace' },
    { key: 'encopt_mod_gop100', value: 'g=100', mode: 'merge' },
    { key: 'encopt_mod_qp', value: 'qp_min=18:qp_max=34', mode: 'merge' },
  ];

  function mergeEncopts(current, snippet, mode) {
    if (mode === 'replace') return snippet;
    const parts = String(current || '').split(':').map((s) => s.trim()).filter(Boolean);
    const additions = String(snippet || '').split(':').map((s) => s.trim()).filter(Boolean);
    const ordered = [];
    const indexByKey = {};
    for (const p of parts) {
      const eq = p.indexOf('=');
      const k = eq > 0 ? p.slice(0, eq).trim() : p;
      if (k in indexByKey) {
        ordered[indexByKey[k]] = p;
      } else {
        indexByKey[k] = ordered.length;
        ordered.push(p);
      }
    }
    for (const a of additions) {
      const eq = a.indexOf('=');
      const k = eq > 0 ? a.slice(0, eq).trim() : a;
      if (k in indexByKey) {
        ordered[indexByKey[k]] = a;
      } else {
        indexByKey[k] = ordered.length;
        ordered.push(a);
      }
    }
    return ordered.join(':');
  }

  function parseEncopts(str) {
    const out = [];
    const seen = {};
    for (const raw of String(str || '').split(':')) {
      const part = raw.trim();
      if (!part) continue;
      const eq = part.indexOf('=');
      const k = eq > 0 ? part.slice(0, eq).trim() : part;
      const v = eq > 0 ? part.slice(eq + 1).trim() : null;
      if (k in seen) {
        out[seen[k]] = { k, v };
      } else {
        seen[k] = out.length;
        out.push({ k, v });
      }
    }
    return out;
  }

  function serializeEncopts(list) {
    return list.map((it) => (it.v === null ? it.k : `${it.k}=${it.v}`)).join(':');
  }

  function parseMbpsFromRate(raw) {
    if (!raw) return '';
    const s = String(raw).trim().toUpperCase();
    const m = s.match(/^(\d+(?:\.\d+)?)\s*([MK]?)$/);
    if (!m) return '';
    const n = parseFloat(m[1]);
    if (!Number.isFinite(n)) return '';
    if (m[2] === 'M') return Number(n.toFixed(1));
    if (m[2] === 'K') return Number((n / 1000).toFixed(2));
    return Number((n / 1000000).toFixed(2));
  }

  function formatMbpsRate(mbps) {
    const n = Number(mbps);
    if (!Number.isFinite(n) || n <= 0) return '';
    if (Math.abs(n - Math.round(n)) < 0.01) return `${Math.round(n)}M`;
    return `${Math.round(n * 1000)}K`;
  }

  function setEncoptKeys(current, updates) {
    const list = parseEncopts(current);
    for (const [k, v] of Object.entries(updates)) {
      const idx = list.findIndex((it) => it.k === k);
      if (v === null || v === undefined || v === '') {
        if (idx >= 0) list.splice(idx, 1);
      } else if (idx >= 0) {
        list[idx].v = String(v);
      } else {
        list.push({ k, v: String(v) });
      }
    }
    return serializeEncopts(list);
  }

  function getEncoptValue(current, key) {
    const item = parseEncopts(current).find((it) => it.k === key);
    return item ? (item.v || '') : '';
  }

  const ProfileEditor = {
    props: ['profile', 'caps', 'presets', 'encOpts', 't', 'previewCmd', 'hideBasePreset'],
    emits: ['load-enc-opts', 'preview', 'copy'],
    setup(props, { emit }) {
      const tab = ref('basic');
      const bitrateUnit = ref('mbps');
      const riskModal = reactive({
        open: false,
        label: '',
        valLabel: '',
        section: '',
        field: '',
        pendingVal: '',
        safeVal: '',
        selectEl: null,
      });

      watch(
        () => props.profile && props.profile.video && props.profile.video.encoder,
        (enc) => { if (enc) emit('load-enc-opts', enc); },
        { immediate: true }
      );
      watch(
        () => props.profile,
        () => { if (tab.value === 'advanced') emit('preview'); },
        { deep: true }
      );
      watch(tab, (v) => { if (v === 'advanced') emit('preview'); });

      const isRkmpp = computed(() => {
        const enc = (props.profile && props.profile.video && props.profile.video.encoder) || '';
        return !enc || enc.includes('rkmpp');
      });

      const rkmppEncoders = computed(() => {
        const order = { h265_rkmpp: 0, h264_rkmpp: 1, mjpeg_rkmpp: 2 };
        return ((props.caps && props.caps.video_encoders) || [])
          .filter((e) => e.includes('rkmpp'))
          .sort((a, b) => (order[a] ?? 99) - (order[b] ?? 99));
      });

      const swEncoders = computed(() =>
        ((props.caps && props.caps.video_encoders) || []).filter((e) => !e.includes('rkmpp'))
      );

      const bitrateDisplay = computed({
        get() {
          const kbps = Number((props.profile && props.profile.video && props.profile.video.bitrate) || 0);
          if (bitrateUnit.value === 'mbps') {
            return kbps ? Number((kbps / 1000).toFixed(2)) : '';
          }
          return kbps || '';
        },
        set(val) {
          const n = Number(val);
          if (!Number.isFinite(n) || n < 0) {
            props.profile.video.bitrate = 0;
            return;
          }
          props.profile.video.bitrate = bitrateUnit.value === 'mbps' ? Math.round(n * 1000) : Math.round(n);
        },
      });

      const rkmppRcMode = computed({
        get() {
          const v = getEncoptValue(props.profile.video.encopts, 'rc_mode').toUpperCase();
          return ['AVBR', 'VBR', 'CBR'].includes(v) ? v : '';
        },
        set(val) {
          const mode = String(val || '').toUpperCase();
          if (!mode) {
            props.profile.video.encopts = setEncoptKeys(props.profile.video.encopts, {
              rc_mode: '', maxrate: '', minrate: '', bufsize: '',
            });
          } else if (mode === 'CBR') {
            props.profile.video.encopts = setEncoptKeys(props.profile.video.encopts, {
              rc_mode: 'CBR', maxrate: '', minrate: '', bufsize: '',
            });
          } else {
            const curMax = getEncoptValue(props.profile.video.encopts, 'maxrate');
            const curMin = getEncoptValue(props.profile.video.encopts, 'minrate');
            const targetMbps = Math.max(4, Math.round((Number(props.profile.video.bitrate) || 18000) / 1000));
            const maxMbps = curMax ? parseMbpsFromRate(curMax) : Math.round(targetMbps * 1.55);
            const minMbps = curMin ? parseMbpsFromRate(curMin) : Math.max(2, Math.round(targetMbps * 0.25));
            props.profile.video.encopts = setEncoptKeys(props.profile.video.encopts, {
              rc_mode: mode,
              maxrate: formatMbpsRate(maxMbps),
              minrate: formatMbpsRate(minMbps),
              bufsize: formatMbpsRate(maxMbps * 2),
            });
          }
        },
      });

      const rkmppMaxMbps = computed({
        get() { return parseMbpsFromRate(getEncoptValue(props.profile.video.encopts, 'maxrate')); },
        set(val) {
          const n = Number(val);
          if (!Number.isFinite(n) || n <= 0) {
            props.profile.video.encopts = setEncoptKeys(props.profile.video.encopts, { maxrate: '', bufsize: '' });
          } else {
            props.profile.video.encopts = setEncoptKeys(props.profile.video.encopts, {
              maxrate: formatMbpsRate(n),
              bufsize: formatMbpsRate(n * 2),
            });
          }
        },
      });

      const rkmppMinMbps = computed({
        get() { return parseMbpsFromRate(getEncoptValue(props.profile.video.encopts, 'minrate')); },
        set(val) {
          const n = Number(val);
          props.profile.video.encopts = setEncoptKeys(props.profile.video.encopts, {
            minrate: (Number.isFinite(n) && n > 0) ? formatMbpsRate(n) : '',
          });
        },
      });

      const rkmppGop = computed({
        get() {
          const g = getEncoptValue(props.profile.video.encopts, 'g');
          return g ? Number(g) : '';
        },
        set(val) {
          const n = Number(val);
          props.profile.video.encopts = setEncoptKeys(props.profile.video.encopts, {
            g: (Number.isFinite(n) && n > 0) ? Math.round(n) : '',
          });
        },
      });

      function setBitrateUnit(u) { bitrateUnit.value = u; }
      function setRkmppGop(val) { rkmppGop.value = val; }

      function setRes(w, h) {
        props.profile.picture.max_width = w;
        props.profile.picture.max_height = h;
      }
      function applyEncoptChip(item) {
        props.profile.video.encopts = mergeEncopts(props.profile.video.encopts, item.value, item.mode);
      }
      function clearEncopts() {
        props.profile.video.encopts = '';
      }

      function onRiskyFilterChange(section, field, labelKey, safeVal, ev) {
        const nextVal = ev.target.value;
        const curVal = props.profile[section][field];
        if (nextVal === safeVal) {
          props.profile[section][field] = nextVal;
          return;
        }
        if (curVal !== safeVal) {
          props.profile[section][field] = nextVal;
          return;
        }
        const opt = ev.target.options && ev.target.options[ev.target.selectedIndex];
        riskModal.section = section;
        riskModal.field = field;
        riskModal.label = props.t(labelKey);
        riskModal.valLabel = opt ? opt.text : nextVal;
        riskModal.pendingVal = nextVal;
        riskModal.safeVal = safeVal;
        riskModal.selectEl = ev.target;
        // Temporarily revert DOM select until user confirms
        ev.target.value = safeVal;
        riskModal.open = true;
      }

      function confirmRiskyFilter() {
        if (riskModal.section && riskModal.field) {
          props.profile[riskModal.section][riskModal.field] = riskModal.pendingVal;
        }
        riskModal.open = false;
      }

      function cancelRiskyFilter() {
        if (riskModal.section && riskModal.field) {
          props.profile[riskModal.section][riskModal.field] = riskModal.safeVal;
        }
        if (riskModal.selectEl) {
          riskModal.selectEl.value = riskModal.safeVal;
        }
        riskModal.open = false;
      }

      function clearOverridesForPreset() {
        props.profile.video.encoder = '';
        props.profile.video.rc = '';
        props.profile.video.hw_decode = 'rkmpp';
        props.profile.video.framerate = '';
        props.profile.video.fr_mode = '';
        // 画面滤镜始终保持安全关闭，网络优化与元数据默认保持开启
        props.profile.picture.crop_mode = 'none';
        props.profile.filters.deinterlace = 'off';
        props.profile.filters.denoise = 'off';
        props.profile.filters.deblock = 'off';
        props.profile.filters.sharpen = 'off';
        props.profile.container.optimize = 'on';
        props.profile.container.keep_metadata = 'on';
        props.profile.audio.select = '';
        props.profile.audio.encoder = '';
        props.profile.audio.fallback = '';
        props.profile.subtitle.select = '';
        emit('preview');
      }
      return {
        tab, isRkmpp, rkmppEncoders, swEncoders, bitrateUnit, setBitrateUnit, bitrateDisplay,
        rkmppRcMode, rkmppMaxMbps, rkmppMinMbps, rkmppGop, setRkmppGop,
        riskModal, onRiskyFilterChange, confirmRiskyFilter, cancelRiskyFilter,
        setRes, clearOverridesForPreset, RKMPP_ENCOPT_PRESETS, applyEncoptChip, clearEncopts,
      };
    },
    template: `
      <div v-if="profile">
        <div class="tabs">
          <button type="button" class="tab-btn" :class="{active: tab==='basic'}" @click="tab='basic'">{{ t('tab_basic') }}</button>
          <button type="button" class="tab-btn" :class="{active: tab==='video'}" @click="tab='video'">{{ t('tab_video') }}</button>
          <button type="button" class="tab-btn" :class="{active: tab==='picture'}" @click="tab='picture'">{{ t('tab_picture') }}</button>
          <button type="button" class="tab-btn" :class="{active: tab==='audio'}" @click="tab='audio'">{{ t('tab_audio') }}</button>
          <button type="button" class="tab-btn" :class="{active: tab==='subtitle'}" @click="tab='subtitle'">{{ t('tab_subtitle') }}</button>
          <button type="button" class="tab-btn" :class="{active: tab==='advanced'}" @click="tab='advanced'">{{ t('tab_advanced') }}</button>
        </div>

        <!-- BASIC -->
        <div class="form-grid" v-if="tab === 'basic'">
          <div class="field col-span-2" v-if="!hideBasePreset">
            <div class="toolbar">
              <label style="font-size:13.5px;font-weight:550;color:var(--text-muted)">{{ t('base_preset') }}</label>
              <button v-if="profile.base_preset" type="button" class="btn btn-sm" @click="clearOverridesForPreset">
                {{ t('follow_preset_all') }}
              </button>
            </div>
            <select v-model="profile.base_preset">
              <option value="">{{ t('no_base_preset') }}</option>
              <optgroup v-for="g in presets" :key="g.category" :label="g.category">
                <option v-for="p in g.presets" :key="p.name" :value="p.name" :title="p.description || p.name">
                  {{ p.name }}
                </option>
              </optgroup>
            </select>
            <div class="hint">{{ t('base_preset_hint') }}</div>
          </div>

          <div class="field">
            <label>{{ t('format') }}</label>
            <select v-model="profile.format">
              <option value="mp4">MP4 (.mp4)</option>
              <option value="mkv">MKV (.mkv)</option>
              <option value="mov">MOV (.mov)</option>
              <option value="webm">WebM (.webm)</option>
            </select>
          </div>

          <div class="field">
            <label>{{ t('video_encoder') }}</label>
            <select v-model="profile.video.encoder">
              <option value="">{{ t('default_follow') }}</option>
              <optgroup v-if="rkmppEncoders.length" :label="t('enc_group_rkmpp')">
                <option v-for="e in rkmppEncoders" :key="e" :value="e">
                  {{ e }} ★ RK3588 HW
                </option>
              </optgroup>
              <optgroup v-if="swEncoders.length" :label="t('enc_group_sw')">
                <option v-for="e in swEncoders" :key="e" :value="e">{{ e }}</option>
              </optgroup>
            </select>
          </div>

          <div class="field">
            <label>{{ t('rate_control') }}</label>
            <select v-model="profile.video.rc">
              <option value="quality">{{ t('rc_quality') }} (-q)</option>
              <option value="bitrate">{{ t('rc_bitrate') }} (-b)</option>
              <option value="">{{ t('default_follow') }}</option>
            </select>
          </div>

          <div class="field" v-if="profile.video.rc === 'quality'">
            <label>{{ t('quality') }} ({{ profile.video.quality }})</label>
            <div class="input-group" style="align-items:center">
              <input type="range" min="0" max="51" step="0.5" v-model.number="profile.video.quality" style="flex:1">
              <input type="number" min="0" max="51" step="0.5" v-model.number="profile.video.quality" style="width:82px;flex:none">
            </div>
          </div>

          <div class="field" v-if="profile.video.rc === 'bitrate'">
            <label>
              {{ t('bitrate_target') }}
              <span class="muted" style="font-weight:450;margin-left:6px" v-if="profile.video.bitrate > 0">
                <template v-if="bitrateUnit === 'mbps'">({{ profile.video.bitrate }} kbps)</template>
                <template v-else>(≈ {{ (profile.video.bitrate / 1000).toFixed(1) }} Mbps)</template>
              </span>
            </label>
            <div class="input-group">
              <input type="number" :min="bitrateUnit === 'mbps' ? 0.5 : 100" :max="bitrateUnit === 'mbps' ? 200 : 200000"
                     :step="bitrateUnit === 'mbps' ? 1 : 500" v-model.number="bitrateDisplay">
              <div class="unit-toggle">
                <button type="button" :class="{active: bitrateUnit === 'mbps'}" @click="setBitrateUnit('mbps')">Mbps</button>
                <button type="button" :class="{active: bitrateUnit === 'kbps'}" @click="setBitrateUnit('kbps')">kbps</button>
              </div>
            </div>
            <div class="hint" v-if="bitrateUnit === 'kbps' && profile.video.bitrate > 0 && profile.video.bitrate < 500"
                 style="color:var(--amber);font-weight:500">
              ⚠️ {{ t('bitrate_low_warn') }}
            </div>
          </div>

          <!-- RKMPP Visual Rate Control Controls -->
          <div class="field col-span-2" v-if="profile.video.rc === 'bitrate' && isRkmpp">
            <div class="rkmpp-rc-box">
              <div class="rkmpp-rc-header">
                <span class="rkmpp-rc-title">⚡ {{ t('rkmpp_rc_panel_title') }}</span>
                <span class="hint">{{ t('rkmpp_rc_sync_hint') }}</span>
              </div>
              <div class="form-grid">
                <div class="field">
                  <label>{{ t('rkmpp_rc_mode') }}</label>
                  <select v-model="rkmppRcMode">
                    <option value="">{{ t('rkmpp_rc_default') }}</option>
                    <option value="AVBR">{{ t('rkmpp_rc_avbr') }}</option>
                    <option value="VBR">{{ t('rkmpp_rc_vbr') }}</option>
                    <option value="CBR">{{ t('rkmpp_rc_cbr') }}</option>
                  </select>
                </div>

                <div class="field">
                  <label>{{ t('rkmpp_gop') }}</label>
                  <div class="input-group">
                    <input type="number" min="0" max="600" step="10" v-model.number="rkmppGop" :placeholder="t('default_follow')">
                    <button type="button" class="btn btn-sm" @click="setRkmppGop(100)">100</button>
                    <button type="button" class="btn btn-sm" @click="setRkmppGop(60)">60</button>
                    <button type="button" class="btn btn-sm" v-if="rkmppGop" @click="setRkmppGop('')">×</button>
                  </div>
                  <div class="hint">{{ t('rkmpp_gop_hint') }}</div>
                </div>

                <template v-if="rkmppRcMode === 'AVBR' || rkmppRcMode === 'VBR'">
                  <div class="field">
                    <label>{{ t('rkmpp_maxrate_mbps') }}</label>
                    <input type="number" min="1" max="200" step="1" v-model.number="rkmppMaxMbps" placeholder="28">
                  </div>
                  <div class="field">
                    <label>{{ t('rkmpp_minrate_mbps') }}</label>
                    <input type="number" min="0.5" max="100" step="1" v-model.number="rkmppMinMbps" placeholder="4">
                  </div>
                </template>
              </div>
            </div>
          </div>

          <div class="field col-span-2" v-if="profile.video.rc === 'quality'">
            <div v-if="(profile.video.encoder || '').includes('rkmpp')" class="hint">
              💡 {{ t('rkmpp_cqp_hint') }}
            </div>
            <div v-else class="hint">{{ t('quality_hint') }}</div>
          </div>
        </div>

        <!-- VIDEO -->
        <div class="form-grid" v-if="tab === 'video'">
          <div class="field">
            <label>{{ t('hw_decode') }}</label>
            <select v-model="profile.video.hw_decode">
              <option value="rkmpp">{{ t('hw_rkmpp') }}</option>
              <option value="none">{{ t('hw_none') }}</option>
              <option value="">{{ t('default_follow') }}</option>
            </select>
            <div class="hint">{{ t('hw_decode_hint') }}</div>
          </div>

          <div class="field">
            <label>{{ t('framerate') }}</label>
            <select v-model="profile.video.framerate">
              <option value="">{{ t('fr_same') }}</option>
              <option v-for="r in ['23.976','24','25','29.97','30','50','59.94','60']" :key="r" :value="r">{{ r }} fps</option>
            </select>
          </div>

          <div class="field">
            <label>{{ t('fr_mode') }}</label>
            <select v-model="profile.video.fr_mode">
              <option value="">{{ t('default_follow') }}</option>
              <option value="vfr">{{ t('fr_vfr') }}</option>
              <option value="cfr">{{ t('fr_cfr') }}</option>
              <option value="pfr">{{ t('fr_pfr') }}</option>
            </select>
          </div>

          <div class="field" v-if="(encOpts[profile.video.encoder]?.preset || []).length">
            <label>{{ t('encoder_preset') }}</label>
            <select v-model="profile.video.encoder_preset">
              <option value="">{{ t('default_follow') }}</option>
              <option v-for="v in encOpts[profile.video.encoder].preset" :key="v" :value="v">{{ v }}</option>
            </select>
          </div>

          <div class="field" v-if="(encOpts[profile.video.encoder]?.profile || []).length">
            <label>{{ t('encoder_profile') }}</label>
            <select v-model="profile.video.encoder_profile">
              <option value="">{{ t('default_follow') }}</option>
              <option v-for="v in encOpts[profile.video.encoder].profile" :key="v" :value="v">{{ v }}</option>
            </select>
          </div>

          <div class="field" v-if="(encOpts[profile.video.encoder]?.level || []).length">
            <label>{{ t('encoder_level') }}</label>
            <select v-model="profile.video.encoder_level">
              <option value="">{{ t('default_follow') }}</option>
              <option v-for="v in encOpts[profile.video.encoder].level" :key="v" :value="v">{{ v }}</option>
            </select>
          </div>

          <div class="field" v-if="(encOpts[profile.video.encoder]?.tune || []).length">
            <label>{{ t('encoder_tune') }}</label>
            <select v-model="profile.video.encoder_tune">
              <option value="">{{ t('default_follow') }}</option>
              <option v-for="v in encOpts[profile.video.encoder].tune" :key="v" :value="v">{{ v }}</option>
            </select>
          </div>

          <div class="field col-span-2">
            <div class="toolbar">
              <label style="font-size:13.5px;font-weight:550;color:var(--text-muted)">{{ t('encopts') }}</label>
              <button v-if="profile.video.encopts" type="button" class="btn btn-sm" @click="clearEncopts">
                {{ t('encopts_clear') }}
              </button>
            </div>
            <input type="text" v-model="profile.video.encopts" placeholder="rc_mode=AVBR:maxrate=28M:minrate=4M:bufsize=56M">
            <div v-if="!profile.video.encoder || (profile.video.encoder || '').includes('rkmpp')">
              <div class="hint" style="margin-top:4px">{{ t('encopts_click_hint') }}</div>
              <div class="tpl-chips">
                <button type="button" class="tpl-chip" v-for="opt in RKMPP_ENCOPT_PRESETS" :key="opt.key"
                        :title="opt.value" @click="applyEncoptChip(opt)">
                  <span>{{ t(opt.key) }}</span>
                </button>
              </div>
            </div>
          </div>

          <div class="field col-span-2">
            <label class="check-inline">
              <input type="checkbox" v-model="profile.video.multi_pass">
              {{ t('multi_pass') }}
            </label>
          </div>
        </div>

        <!-- PICTURE & FILTERS -->
        <div class="form-grid" v-if="tab === 'picture'">
          <div class="field">
            <label>{{ t('max_width') }}</label>
            <input type="number" min="0" step="2" v-model.number="profile.picture.max_width">
          </div>
          <div class="field">
            <label>{{ t('max_height') }}</label>
            <input type="number" min="0" step="2" v-model.number="profile.picture.max_height">
          </div>
          <div class="field col-span-2">
            <div class="btn-row">
              <button type="button" class="btn btn-sm" @click="setRes(0, 0)">{{ t('res_original') }}</button>
              <button type="button" class="btn btn-sm" @click="setRes(3840, 2160)">4K (3840×2160)</button>
              <button type="button" class="btn btn-sm" @click="setRes(1920, 1080)">1080p (1920×1080)</button>
              <button type="button" class="btn btn-sm" @click="setRes(1280, 720)">720p (1280×720)</button>
            </div>
            <div class="hint">{{ t('size_hint') }}</div>
          </div>

          <div class="field col-span-2">
            <div class="warn-banner-inline">⚠️ {{ t('filter_default_off_banner') }}</div>
          </div>

          <div class="field">
            <label>{{ t('crop_mode') }}</label>
            <select :value="profile.picture.crop_mode" @change="onRiskyFilterChange('picture', 'crop_mode', 'crop_mode', 'none', $event)">
              <option value="none">{{ t('crop_none') }}</option>
              <option value="auto">{{ t('crop_auto') }}</option>
              <option value="conservative">{{ t('crop_conservative') }}</option>
              <option value="">{{ t('default_follow') }}</option>
            </select>
          </div>

          <div class="field">
            <label>{{ t('deinterlace') }}</label>
            <select :value="profile.filters.deinterlace" @change="onRiskyFilterChange('filters', 'deinterlace', 'deinterlace', 'off', $event)">
              <option value="off">{{ t('off') }}</option>
              <option value="decomb">Decomb</option>
              <option value="bwdif">Bwdif</option>
              <option value="yadif">Yadif</option>
              <option value="">{{ t('default_follow') }}</option>
            </select>
          </div>

          <div class="field">
            <label>{{ t('denoise') }}</label>
            <select :value="profile.filters.denoise" @change="onRiskyFilterChange('filters', 'denoise', 'denoise', 'off', $event)">
              <option value="off">{{ t('off') }}</option>
              <option value="hqdn3d=light">HQDN3D Light</option>
              <option value="hqdn3d=medium">HQDN3D Medium</option>
              <option value="hqdn3d=strong">HQDN3D Strong</option>
              <option value="nlmeans=light">NLMeans Light</option>
              <option value="nlmeans=medium">NLMeans Medium</option>
              <option value="">{{ t('default_follow') }}</option>
            </select>
          </div>

          <div class="field">
            <label>{{ t('sharpen') }}</label>
            <select :value="profile.filters.sharpen" @change="onRiskyFilterChange('filters', 'sharpen', 'sharpen', 'off', $event)">
              <option value="off">{{ t('off') }}</option>
              <option value="unsharp=light">Unsharp Light</option>
              <option value="unsharp=medium">Unsharp Medium</option>
              <option value="lapsharp=light">LapSharp Light</option>
              <option value="lapsharp=medium">LapSharp Medium</option>
              <option value="">{{ t('default_follow') }}</option>
            </select>
          </div>

          <div class="field">
            <label>{{ t('deblock') }}</label>
            <select :value="profile.filters.deblock" @change="onRiskyFilterChange('filters', 'deblock', 'deblock', 'off', $event)">
              <option value="off">{{ t('off') }}</option>
              <option value="ultralight">Ultralight</option>
              <option value="light">Light</option>
              <option value="medium">Medium</option>
              <option value="strong">Strong</option>
              <option value="">{{ t('default_follow') }}</option>
            </select>
          </div>

          <div class="field">
            <label>{{ t('rotate') }}</label>
            <select v-model="profile.filters.rotate">
              <option value="">{{ t('none') }}</option>
              <option value="90">90°</option>
              <option value="180">180°</option>
              <option value="270">270°</option>
              <option value="hflip">{{ t('hflip') }}</option>
            </select>
          </div>

          <div class="field col-span-2">
            <label class="check-inline">
              <input type="checkbox" v-model="profile.filters.grayscale">
              {{ t('grayscale') }}
            </label>
          </div>
        </div>

        <!-- AUDIO -->
        <div class="form-grid" v-if="tab === 'audio'">
          <div class="field">
            <label>{{ t('audio_select') }}</label>
            <select v-model="profile.audio.select">
              <option value="all">{{ t('a_all') }}</option>
              <option value="first">{{ t('a_first') }}</option>
              <option value="tracks">{{ t('a_tracks') }}</option>
              <option value="none">{{ t('a_none') }}</option>
              <option value="">{{ t('default_follow') }}</option>
            </select>
          </div>

          <div class="field" v-if="profile.audio.select === 'tracks'">
            <label>{{ t('a_tracks') }}</label>
            <input type="text" v-model="profile.audio.tracks" placeholder="1,2">
            <div class="hint">{{ t('tracks_hint') }}</div>
          </div>

          <div class="field" v-if="profile.audio.select === 'all' || profile.audio.select === 'first'">
            <label>{{ t('lang_list') }}</label>
            <input type="text" v-model="profile.audio.lang_list" placeholder="chi,zho,eng">
            <div class="hint">{{ t('lang_hint') }}</div>
          </div>

          <template v-if="profile.audio.select !== 'none'">
            <div class="field">
              <label>{{ t('audio_encoder') }}</label>
              <select v-model="profile.audio.encoder">
                <option value="">{{ t('default_follow') }}</option>
                <option v-for="a in caps.audio_encoders" :key="a" :value="a">{{ a }}</option>
              </select>
            </div>

            <div class="field">
              <label>{{ t('audio_fallback') }}</label>
              <select v-model="profile.audio.fallback">
                <option value="">{{ t('default_follow') }}</option>
                <option v-for="a in caps.audio_encoders.filter(x => !x.startsWith('copy') && x !== 'none')" :key="a" :value="a">{{ a }}</option>
              </select>
            </div>

            <div class="field">
              <label>{{ t('audio_bitrate') }} ({{ t('bitrate_auto') }})</label>
              <input type="number" min="0" max="1536" step="16" v-model.number="profile.audio.bitrate">
            </div>

            <div class="field">
              <label>{{ t('mixdown') }}</label>
              <select v-model="profile.audio.mixdown">
                <option value="">{{ t('default_follow') }}</option>
                <option value="mono">Mono</option>
                <option value="stereo">Stereo (2.0)</option>
                <option value="5point1">5.1 Surround</option>
                <option value="7point1">7.1 Surround</option>
              </select>
            </div>
          </template>
        </div>

        <!-- SUBTITLES -->
        <div class="form-grid" v-if="tab === 'subtitle'">
          <div class="field">
            <label>{{ t('subtitle_select') }}</label>
            <select v-model="profile.subtitle.select">
              <option value="all">{{ t('s_all') }}</option>
              <option value="first">{{ t('s_first') }}</option>
              <option value="tracks">{{ t('s_tracks') }}</option>
              <option value="none">{{ t('s_none') }}</option>
              <option value="">{{ t('default_follow') }}</option>
            </select>
          </div>

          <div class="field" v-if="profile.subtitle.select === 'tracks'">
            <label>{{ t('s_tracks') }}</label>
            <input type="text" v-model="profile.subtitle.tracks" placeholder="1,2">
            <div class="hint">{{ t('tracks_hint') }}</div>
          </div>

          <div class="field" v-if="profile.subtitle.select === 'all' || profile.subtitle.select === 'first'">
            <label>{{ t('lang_list') }}</label>
            <input type="text" v-model="profile.subtitle.lang_list" placeholder="chi,zho,eng">
            <div class="hint">{{ t('lang_hint') }}</div>
          </div>

          <div class="field col-span-2" v-if="profile.subtitle.select && profile.subtitle.select !== 'none'">
            <div class="btn-row" style="gap:18px">
              <label class="check-inline">
                <input type="checkbox" v-model="profile.subtitle.burn">
                {{ t('burn_subtitle') }}
              </label>
              <label class="check-inline">
                <input type="checkbox" v-model="profile.subtitle.default">
                {{ t('default_subtitle') }}
              </label>
            </div>
          </div>
        </div>

        <!-- ADVANCED -->
        <div class="form-grid" v-if="tab === 'advanced'">
          <div class="field">
            <label>{{ t('optimize') }}</label>
            <select v-model="profile.container.optimize">
              <option value="">{{ t('default_follow') }}</option>
              <option value="on">{{ t('on') }}</option>
              <option value="off">{{ t('off') }}</option>
            </select>
          </div>

          <div class="field">
            <label>{{ t('markers') }}</label>
            <select v-model="profile.container.markers">
              <option value="">{{ t('default_follow') }}</option>
              <option value="on">{{ t('on') }}</option>
              <option value="off">{{ t('off') }}</option>
            </select>
          </div>

          <div class="field">
            <label>{{ t('keep_metadata') }}</label>
            <select v-model="profile.container.keep_metadata">
              <option value="">{{ t('default_follow') }}</option>
              <option value="on">{{ t('on') }}</option>
              <option value="off">{{ t('off') }}</option>
            </select>
          </div>

          <div class="field col-span-2">
            <label>{{ t('extra_args') }}</label>
            <input type="text" v-model="profile.extra_args" placeholder="--start-at seconds:10 --stop-at seconds:60">
            <div class="hint">{{ t('extra_args_hint') }}</div>
          </div>

          <div class="field col-span-2" v-if="previewCmd !== undefined">
            <div class="toolbar">
              <label style="font-size:12.5px;color:var(--text-muted)">{{ t('preview_command') }}</label>
              <div class="btn-row">
                <button type="button" class="btn btn-sm" @click="$emit('preview')">{{ t('refresh') }}</button>
                <button type="button" class="btn btn-sm" @click="$emit('copy', previewCmd)">{{ t('copy') }}</button>
              </div>
            </div>
            <div class="code-box" style="max-height:130px">{{ previewCmd || '…' }}</div>
          </div>
        </div>

        <!-- Risky Filter Confirmation Modal -->
        <div class="modal-backdrop" v-if="riskModal.open" @click.self="cancelRiskyFilter">
          <div class="modal" style="max-width:480px">
            <div class="modal-header">
              <div class="modal-title" style="color:var(--amber)">⚠️ {{ t('filter_risk_title') }}</div>
              <button type="button" class="btn btn-sm" @click="cancelRiskyFilter">×</button>
            </div>
            <div class="modal-body" style="line-height:1.65;font-size:14.5px">
              {{ t('filter_risk_body', { name: riskModal.label, val: riskModal.valLabel }) }}
            </div>
            <div class="modal-footer">
              <button type="button" class="btn btn-primary" @click="cancelRiskyFilter">{{ t('filter_risk_cancel') }}</button>
              <button type="button" class="btn btn-danger" @click="confirmRiskyFilter">{{ t('filter_risk_confirm') }}</button>
            </div>
          </div>
        </div>
      </div>
    `,
  };

  // =========================================================================
  // Main Root App
  // =========================================================================
  const app = createApp({
    setup() {
      const lang = ref(localStorage.getItem('hbw_lang') || 'zh');
      const themeMode = ref(localStorage.getItem('hbw_theme') || 'dark'); // 'light' | 'dark' | 'auto'
      const mqDark = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : { matches: true };
      const sysDark = ref(!!mqDark.matches);
      if (mqDark.addEventListener) {
        mqDark.addEventListener('change', (e) => { sysDark.value = e.matches; });
      }
      const theme = computed(() => (themeMode.value === 'auto' ? (sysDark.value ? 'dark' : 'light') : themeMode.value));
      watch(theme, (val) => { document.documentElement.setAttribute('data-theme', val); }, { immediate: true });

      function setThemeMode(mode) {
        themeMode.value = mode;
        localStorage.setItem('hbw_theme', mode);
      }

      function toggleTheme() {
        setThemeMode(theme.value === 'dark' ? 'light' : 'dark');
      }

      function t(key, vars) {
        const dict = (window.I18N && window.I18N[lang.value]) || window.I18N.zh;
        let s = dict[key] !== undefined ? dict[key] : (window.I18N.en[key] || key);
        if (vars) {
          Object.keys(vars).forEach((k) => { s = s.replace('{' + k + '}', vars[k]); });
        }
        return s;
      }

      function setLang(code) {
        if (lang.value === code) return;
        lang.value = code;
        localStorage.setItem('hbw_lang', lang.value);
        document.title = t('app_title');
      }

      function toggleLang() {
        setLang(lang.value === 'zh' ? 'en' : 'zh');
      }

      // Toasts
      const toasts = ref([]);
      let toastSeq = 0;
      function toast(msg, kind = 'ok') {
        const id = ++toastSeq;
        toasts.value.push({ id, msg, kind });
        setTimeout(() => {
          toasts.value = toasts.value.filter((x) => x.id !== id);
        }, 3400);
      }

      // API helper
      const auth = reactive({ ready: false, enabled: true, authenticated: false });
      const loginForm = reactive({ password: '', remember: true, error: '', busy: false });

      async function api(url, opts = {}) {
        const init = {
          method: opts.method || 'GET',
          headers: Object.assign({}, opts.headers || {}),
          credentials: 'same-origin',
        };
        if (opts.body !== undefined) {
          init.headers['Content-Type'] = 'application/json';
          init.body = JSON.stringify(opts.body);
        }
        const resp = await fetch(url, init);
        if (resp.status === 401 && url !== '/api/login') {
          auth.authenticated = false;
          throw new Error('unauthorized');
        }
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          throw new Error(data.detail || `HTTP ${resp.status}`);
        }
        return data;
      }

      // Navigation & Global State
      const view = ref('queue');
      const state = reactive({
        queue: { paused: false, max_concurrent: 1, running: 0, queued: 0 },
        jobs: [],
        counts: {},
        system: { cpu: null, memory: null, temperature: null, time: 0 },
        rkmpp: { checked: false, available: false, encoders: [], hw_decode: false, devices: {} },
        watcher: { last_scan: 0, pending: 0, error: '' },
      });

      const rkmppTooltip = computed(() => {
        const r = state.rkmpp;
        if (!r.checked) return t('rkmpp_checking');
        const parts = [];
        parts.push('Encoders: ' + (r.encoders && r.encoders.length ? r.encoders.join(', ') : 'none'));
        parts.push('HW Decode: ' + (r.hw_decode ? 'rkmpp' : 'off'));
        if (r.devices) {
          const devs = Object.entries(r.devices).map(([k, v]) => `/dev/${k}: ${v ? 'OK' : 'missing'}`).join(', ');
          if (devs) parts.push(devs);
        }
        return parts.join('\n');
      });

      const caps = reactive({
        ok: true, error: '', version: '',
        video_encoders: ['h265_rkmpp', 'h264_rkmpp', 'x265', 'x264'],
        audio_encoders: ['copy', 'av_aac', 'ac3', 'eac3', 'mp3', 'flac24', 'none'],
      });
      const encOpts = reactive({});
      const presets = ref([]);
      const customPresets = ref([]);
      const profiles = ref([]);
      const env = reactive({
        browse_roots: ['/storage', '/watch', '/output'],
        default_output: '/output',
        auth_enabled: true,
        version: '1.0.0',
        handbrake_cli: '/usr/local/bin/HandBrakeCLI',
        handbrake_version: '',
        handbrake_ok: true,
        handbrake_error: '',
        output_uid: -1,
        output_gid: -1,
        data_dir: '/config/webui',
      });
      const disks = ref([]);

      // Running / Queued jobs split
      const runningJobs = computed(() => state.jobs.filter((j) => j.status === 'running' || j.status === 'paused'));
      const queuedJobs = computed(() => state.jobs.filter((j) => j.status === 'queued'));
      const activeCount = computed(() => state.jobs.length);

      const batchOverview = computed(() => {
        const all = state.jobs || [];
        if (!all.length) return null;
        let totalBytes = 0;
        let doneBytes = 0;
        let runningEtaMax = 0;
        let runningThroughput = 0; // bytes / sec
        let queuedBytes = 0;
        const now = state.system.time || (Date.now() / 1000);
        for (const j of all) {
          const sz = Number(j.src_size || 0) || 1;
          totalBytes += sz;
          if (j.status === 'running' || j.status === 'paused') {
            const pct = Math.min(100, Math.max(0, Number(j.progress || 0))) / 100;
            doneBytes += sz * pct;
            if (j.eta && j.eta > runningEtaMax) runningEtaMax = Number(j.eta);
            if (j.status === 'running' && j.started_at && pct > 0.02) {
              const elapsed = Math.max(1, now - j.started_at);
              runningThroughput += (sz * pct) / elapsed;
            }
          } else {
            queuedBytes += sz;
          }
        }
        const pct = totalBytes > 0 ? Math.min(100, (100 * doneBytes) / totalBytes) : 0;
        let estRemaining = runningEtaMax;
        if (queuedBytes > 0 && runningThroughput > 0) {
          estRemaining += Math.round(queuedBytes / runningThroughput);
        }
        return {
          totalCount: all.length,
          runningCount: runningJobs.value.length,
          queuedCount: queuedJobs.value.length,
          totalBytes,
          progress: pct,
          estRemaining: estRemaining > 0 ? estRemaining : 0,
        };
      });

      async function fetchState() {
        if (!auth.authenticated) return;
        try {
          const d = await api('/api/state');
          Object.assign(state.queue, d.queue || {});
          state.jobs = d.jobs || [];
          state.counts = d.counts || {};
          Object.assign(state.system, d.system || {});
          if (d.rkmpp) Object.assign(state.rkmpp, d.rkmpp);
          Object.assign(state.watcher, d.watcher || {});
        } catch (_) { /* ignore transient poll errors */ }
      }

      async function loadEncOpts(enc) {
        if (!enc || encOpts[enc]) return;
        try {
          encOpts[enc] = await api('/api/encoder-options/' + encodeURIComponent(enc));
        } catch (_) {
          encOpts[enc] = {};
        }
      }

      // =====================================================================
      // Queue actions
      // =====================================================================
      async function queueAction(act, body) {
        if (act === 'clear' && !confirm(t('confirm_clear_queued'))) return;
        try {
          await api('/api/queue/' + act, { method: 'POST', body: body || {} });
          await fetchState();
        } catch (e) { toast(e.message, 'err'); }
      }

      async function jobAction(jid, act) {
        if (act === 'cancel' && !confirm(t('confirm_cancel_job'))) return;
        try {
          await api(`/api/jobs/${jid}/${act}`, { method: 'POST' });
          await fetchState();
          if (view.value === 'history') loadHistory();
        } catch (e) { toast(e.message, 'err'); }
      }

      // =====================================================================
      // Add Jobs & File Browser
      // =====================================================================
      const browser = reactive({
        path: '',
        parent: null,
        entries: [],
        onlyVideos: false,
        hideTranscoded: false,
        sortBy: 'name',      // 'name' | 'size' | 'mtime'
        sortDir: 'asc',      // 'asc' | 'desc'
        filter: '',
        selected: [],
        recursive: true,
        count: 0,
        totalSize: 0,
        loading: false,
        specs: {},
        scanningSpecs: false,
        scanDone: 0,
        scanTotal: 0,
      });
      let _scanSeq = 0;

      const newJob = reactive({
        profileId: '',
        selectedPreset: '',
        customize: false,
        profile: defaultProfile(),
        output: defaultOutput('/output'),
        previewCmd: '',
        submitting: false,
      });

      function _presetFollowProfile(presetName) {
        const p = defaultProfile();
        p.base_preset = presetName || '';
        p.video.encoder = '';
        p.video.rc = '';
        p.video.encopts = '';
        p.video.hw_decode = 'rkmpp';
        p.video.framerate = '';
        p.video.fr_mode = '';
        p.picture.max_width = 0;
        p.picture.max_height = 0;
        p.picture.crop_mode = 'none';
        p.filters.deinterlace = 'off';
        p.filters.denoise = 'off';
        p.filters.deblock = 'off';
        p.filters.sharpen = 'off';
        p.audio.select = '';
        p.audio.encoder = '';
        p.audio.fallback = '';
        p.subtitle.select = '';
        p.container.optimize = 'on';
        p.container.keep_metadata = 'on';
        return p;
      }

      function _firstPresetName() {
        for (const g of presets.value || []) {
          if (g.presets && g.presets.length) return g.presets[0].name;
        }
        return '';
      }

      const newJobSummary = computed(() => {
        const p = newJob.profile;
        if (!p || !p.video) return [];
        const v = p.video;
        const pic = p.picture || {};
        const au = p.audio || {};
        const items = [];

        // Codec
        const codecLabel = v.encoder
          ? formatCodec(v.encoder)
          : (p.base_preset ? t('follow_preset_short') : '—');
        items.push({ key: t('summary_codec'), val: codecLabel });

        // HW Decode
        const hwLabel = v.hw_decode === 'rkmpp'
          ? t('hw_rkmpp')
          : (v.hw_decode === 'none' ? t('hw_none') : t('follow_preset_short'));
        items.push({ key: t('summary_decode'), val: hwLabel });

        // Resolution
        const mw = Number(pic.max_width || 0);
        const mh = Number(pic.max_height || 0);
        const resLabel = (mw || mh) ? `≤ ${mw || '∞'}×${mh || '∞'}` : t('res_original');
        items.push({ key: t('summary_res'), val: resLabel });

        // Rate / Quality
        let rateLabel = t('follow_preset_short');
        if (v.rc === 'quality' && v.quality !== '' && v.quality !== null && v.quality !== undefined) {
          rateLabel = `QP ${v.quality}`;
        } else if (v.rc === 'bitrate' && Number(v.bitrate) > 0) {
          const kbps = Number(v.bitrate);
          const mbpsStr = kbps >= 1000
            ? `${(kbps / 1000).toFixed(kbps % 1000 === 0 ? 0 : 1)} Mbps`
            : `${kbps} kbps`;
          const rcMode = getEncoptValue(v.encopts, 'rc_mode').toUpperCase();
          const maxRate = getEncoptValue(v.encopts, 'maxrate');
          if ((rcMode === 'AVBR' || rcMode === 'VBR') && maxRate) {
            rateLabel = `${rcMode} ${mbpsStr} (${t('peak_short')} ${maxRate})`;
          } else if (rcMode) {
            rateLabel = `${rcMode} ${mbpsStr}`;
          } else {
            rateLabel = mbpsStr;
          }
        }
        items.push({ key: t('summary_rate'), val: rateLabel });

        // Frame rate
        items.push({ key: t('summary_fps'), val: v.framerate ? `${v.framerate} fps` : t('fr_same') });

        // Container
        items.push({ key: t('summary_container'), val: (p.format || 'mp4').toUpperCase() });

        // Audio
        const auLabel = au.select === 'none'
          ? t('a_none')
          : (au.encoder === 'copy' ? t('audio_copy_short') : (au.encoder || t('follow_preset_short')));
        items.push({ key: t('summary_audio'), val: auLabel });

        return items;
      });

      const filteredEntries = computed(() => {
        const kw = browser.filter.trim().toLowerCase();
        const list = browser.entries.filter((e) => {
          if (browser.onlyVideos && !e.is_dir && !e.is_video) return false;
          if (browser.hideTranscoded && !e.is_dir && e.transcoded) return false;
          if (kw && !e.name.toLowerCase().includes(kw)) return false;
          return true;
        });
        const dir = browser.sortDir === 'desc' ? -1 : 1;
        const key = browser.sortBy;
        return list.slice().sort((a, b) => {
          if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
          if (key === 'size') {
            const diff = (a.size || 0) - (b.size || 0);
            if (diff !== 0) return diff * dir;
          } else if (key === 'mtime') {
            const diff = (a.mtime || 0) - (b.mtime || 0);
            if (diff !== 0) return diff * dir;
          }
          return a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' }) * dir;
        });
      });

      function toggleSortDir() {
        browser.sortDir = browser.sortDir === 'asc' ? 'desc' : 'asc';
      }

      function stopScanSpecs() {
        _scanSeq++;
        browser.scanningSpecs = false;
      }

      async function scanVisibleSpecs() {
        const seq = ++_scanSeq;
        const vids = filteredEntries.value.filter((e) => e.is_video && !browser.specs[e.path]);
        if (!vids.length) return;
        browser.scanningSpecs = true;
        browser.scanDone = 0;
        browser.scanTotal = vids.length;
        try {
          for (const e of vids) {
            if (seq !== _scanSeq) return;
            try {
              const info = await api('/api/fs/scan', { method: 'POST', body: { path: e.path } });
              if (seq !== _scanSeq) return;
              browser.specs[e.path] = info;
            } catch (_) {
              // skip unreadable file
            }
            browser.scanDone++;
          }
        } finally {
          if (seq === _scanSeq) browser.scanningSpecs = false;
        }
      }

      const breadcrumbs = computed(() => {
        const p = browser.path;
        if (!p) return [];
        const norm = p.replace(/\\/g, '/');
        const roots = env.browse_roots || [];
        let matchedRoot = '';
        for (const r of roots) {
          const rn = r.replace(/\\/g, '/').replace(/\/$/, '');
          if (norm === rn || norm.startsWith(rn + '/')) {
            if (rn.length > matchedRoot.length) matchedRoot = r;
          }
        }
        if (!matchedRoot) return [{ label: p, path: p }];
        const sep = p.includes('\\') ? '\\' : '/';
        const rootClean = matchedRoot.replace(/[\\/]$/, '');
        const rest = p.slice(rootClean.length).replace(/^[\\/]/, '');
        const crumbs = [{ label: rootClean, path: rootClean }];
        if (rest) {
          let acc = rootClean;
          for (const seg of rest.split(/[\\/]/).filter(Boolean)) {
            acc = acc + sep + seg;
            crumbs.push({ label: seg, path: acc });
          }
        }
        return crumbs;
      });

      async function browseTo(path, silentFallback = false) {
        stopScanSpecs();
        browser.loading = true;
        try {
          const d = await api('/api/fs?path=' + encodeURIComponent(path || ''));
          browser.path = d.path;
          browser.parent = d.parent;
          browser.entries = d.entries || [];
          browser.filter = '';
        } catch (e) {
          if (silentFallback && path) {
            browser.loading = false;
            return browseTo('', false);
          }
          toast(e.message, 'err');
        } finally {
          browser.loading = false;
        }
      }

      function isSelected(p) {
        return browser.selected.includes(p);
      }

      function toggleSelect(entry) {
        const idx = browser.selected.indexOf(entry.path);
        if (idx >= 0) browser.selected.splice(idx, 1);
        else browser.selected.push(entry.path);
        updateSelectionCount();
      }

      function onRowClick(entry) {
        if (entry.is_dir && browser.path === '') {
          browseTo(entry.path);
          return;
        }
        toggleSelect(entry);
      }

      function selectAllVideos() {
        const vids = filteredEntries.value.filter((e) => e.is_video).map((e) => e.path);
        const set = new Set([...browser.selected, ...vids]);
        browser.selected = Array.from(set);
        updateSelectionCount();
      }

      function clearSelection() {
        browser.selected = [];
        browser.count = 0;
        browser.totalSize = 0;
      }

      async function updateSelectionCount() {
        if (!browser.selected.length) {
          browser.count = 0;
          browser.totalSize = 0;
          return;
        }
        try {
          const d = await api('/api/fs/count', {
            method: 'POST',
            body: {
              paths: browser.selected,
              recursive: browser.recursive,
              skip_transcoded: browser.hideTranscoded,
            },
          });
          browser.count = d.count;
          browser.totalSize = d.size;
        } catch (_) { /* ignore */ }
      }

      watch(() => browser.recursive, updateSelectionCount);
      watch(() => browser.hideTranscoded, (hide) => {
        if (hide) {
          const donePaths = new Set(browser.entries.filter((e) => e.transcoded).map((e) => e.path));
          browser.selected = browser.selected.filter((p) => !donePaths.has(p));
        }
        updateSelectionCount();
      });

      function onNewJobProfileChange() {
        if (newJob.profileId === '__preset__') {
          if (!newJob.selectedPreset) {
            newJob.selectedPreset = _firstPresetName();
          }
          newJob.profile = _presetFollowProfile(newJob.selectedPreset);
          return;
        }
        const found = profiles.value.find((p) => p.id === Number(newJob.profileId));
        if (found) {
          newJob.profile = clone(found.data);
        }
      }

      function onNewJobPresetChange() {
        if (newJob.profileId === '__preset__') {
          newJob.profile.base_preset = newJob.selectedPreset || '';
        }
      }

      async function refreshNewJobPreview() {
        const src = browser.selected[0] || '/storage/example.mkv';
        try {
          const d = await api('/api/profiles/preview', {
            method: 'POST',
            body: { profile: newJob.profile, source: src },
          });
          newJob.previewCmd = d.command;
        } catch (e) {
          newJob.previewCmd = '# ' + e.message;
        }
      }

      async function saveInlineAsProfile() {
        const name = prompt(t('profile_name_prompt'));
        if (!name || !name.trim()) return;
        try {
          const created = await api('/api/profiles', {
            method: 'POST',
            body: { name: name.trim(), data: newJob.profile },
          });
          await loadProfiles();
          newJob.profileId = created.id;
          newJob.customize = false;
          toast(t('profile_saved'));
        } catch (e) { toast(e.message, 'err'); }
      }

      async function submitJobs() {
        if (!browser.selected.length) {
          toast(t('nothing_selected'), 'err');
          return;
        }
        if (newJob.profileId === '__preset__' && !newJob.selectedPreset) {
          toast(t('hb_preset_required'), 'err');
          return;
        }
        newJob.submitting = true;
        try {
          const body = {
            paths: browser.selected,
            recursive: browser.recursive,
            skip_transcoded: browser.hideTranscoded,
            output: newJob.output,
          };
          if (newJob.profileId === '__preset__') {
            newJob.profile.base_preset = newJob.selectedPreset;
            body.profile_name = newJob.selectedPreset + (newJob.customize ? ' *' : '');
            body.profile = newJob.profile;
          } else if (!newJob.customize && newJob.profileId) {
            body.profile_id = Number(newJob.profileId);
          } else {
            const base = profiles.value.find((p) => p.id === Number(newJob.profileId));
            body.profile_name = base ? base.name + ' *' : 'Custom';
            body.profile = newJob.profile;
          }
          const res = await api('/api/jobs', { method: 'POST', body });
          toast(t('added_jobs', { n: res.count }));
          clearSelection();
          await fetchState();
          view.value = 'queue';
        } catch (e) {
          toast(e.message, 'err');
        } finally {
          newJob.submitting = false;
        }
      }

      async function createNewFolder(targetPath, afterFn) {
        if (!targetPath) return;
        const name = prompt(t('folder_name'));
        if (!name || !name.trim()) return;
        try {
          await api('/api/fs/mkdir', { method: 'POST', body: { path: targetPath, name: name.trim() } });
          if (afterFn) await afterFn();
        } catch (e) { toast(e.message, 'err'); }
      }

      // Media Scan Modal
      const mediaModal = reactive({ open: false, path: '', loading: false, info: null, error: '' });
      async function scanMedia(path) {
        mediaModal.open = true;
        mediaModal.path = path;
        mediaModal.loading = true;
        mediaModal.info = null;
        mediaModal.error = '';
        try {
          const info = await api('/api/fs/scan', { method: 'POST', body: { path } });
          mediaModal.info = info;
          browser.specs[path] = info;
        } catch (e) {
          mediaModal.error = e.message;
        } finally {
          mediaModal.loading = false;
        }
      }

      // Directory Picker Modal
      const dirPicker = reactive({
        open: false, path: '', parent: null, entries: [], callback: null, allMounts: false,
      });
      async function loadPickerDir(p, silentFallback = false) {
        try {
          const qs = 'path=' + encodeURIComponent(p || '') + (dirPicker.allMounts ? '&all_mounts=1' : '');
          const d = await api('/api/fs?' + qs);
          dirPicker.path = d.path;
          dirPicker.parent = d.parent;
          dirPicker.entries = (d.entries || []).filter((e) => e.is_dir);
        } catch (e) {
          if (silentFallback && p) {
            return loadPickerDir('', false);
          }
          toast(e.message, 'err');
        }
      }
      function openDirPicker(initialPath, cb, allMounts = false) {
        dirPicker.open = true;
        dirPicker.allMounts = !!allMounts;
        dirPicker.callback = cb;
        loadPickerDir(initialPath || '', true);
      }
      function confirmDirPicker() {
        if (dirPicker.path && dirPicker.callback) {
          dirPicker.callback(dirPicker.path);
        }
        dirPicker.open = false;
      }

      // =====================================================================
      // History & Job Details / Logs
      // =====================================================================
      const history = reactive({
        items: [], total: 0, status: '', profile: '', dateFrom: '', dateTo: '',
        q: '', page: 1, size: 30, loading: false, profiles: [],
        stats: { done_count: 0, src_bytes: 0, out_bytes: 0, saved_bytes: 0, ratio_pct: 0 },
      });

      const previewModal = reactive({ open: false, job: null, url: '' });
      function openVideoPreview(j) {
        if (!j || !j.output) return;
        previewModal.job = j;
        previewModal.url = '/api/media/stream?path=' + encodeURIComponent(j.output);
        previewModal.open = true;
      }
      function closeVideoPreview() {
        previewModal.open = false;
        previewModal.url = '';
        previewModal.job = null;
      }

      function _fmtDateInput(d) {
        const pad = (x) => String(x).padStart(2, '0');
        return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
      }

      function setHistoryDatePreset(kind) {
        const now = new Date();
        const to = _fmtDateInput(now);
        const start = new Date(now);
        if (kind === '7d') start.setDate(start.getDate() - 6);
        else if (kind === '30d') start.setDate(start.getDate() - 29);
        history.dateFrom = _fmtDateInput(start);
        history.dateTo = to;
        history.page = 1;
        loadHistory();
      }

      function resetHistoryFilters() {
        history.status = '';
        history.profile = '';
        history.dateFrom = '';
        history.dateTo = '';
        history.q = '';
        history.page = 1;
        loadHistory();
      }

      async function loadHistory() {
        history.loading = true;
        try {
          const qs = new URLSearchParams({
            scope: 'history', status: history.status, profile: history.profile,
            date_from: history.dateFrom, date_to: history.dateTo,
            q: history.q, page: String(history.page), size: String(history.size),
          });
          const d = await api('/api/jobs?' + qs.toString());
          history.items = d.items || [];
          history.total = d.total || 0;
          history.profiles = d.profiles || [];
          history.stats = d.stats || { done_count: 0, src_bytes: 0, out_bytes: 0, saved_bytes: 0, ratio_pct: 0 };
        } catch (e) { toast(e.message, 'err'); }
        finally { history.loading = false; }
      }

      async function deleteHistoryJob(jid) {
        try {
          await api('/api/jobs/' + jid, { method: 'DELETE' });
          loadHistory();
        } catch (e) { toast(e.message, 'err'); }
      }

      async function clearHistory(statuses) {
        if (!confirm(t('confirm_clear_history'))) return;
        try {
          await api('/api/history/clear', { method: 'POST', body: { statuses } });
          history.page = 1;
          loadHistory();
        } catch (e) { toast(e.message, 'err'); }
      }

      function compressionRatio(job) {
        if (!job.src_size || !job.out_size) return '';
        const diff = ((job.out_size - job.src_size) / job.src_size) * 100;
        return (diff >= 0 ? '+' : '') + diff.toFixed(0) + '%';
      }

      // Detail Modal
      const detailModal = reactive({ open: false, job: null });
      async function openJobDetail(jid) {
        try {
          detailModal.job = await api('/api/jobs/' + jid);
          detailModal.open = true;
        } catch (e) { toast(e.message, 'err'); }
      }

      // Log Modal (with live tailing)
      const logModal = reactive({ open: false, jid: 0, text: '', offset: 0, autoScroll: true });
      const logBoxRef = ref(null);
      let logTimer = null;

      async function fetchLogChunk(reset = false) {
        if (!logModal.open || !logModal.jid) return;
        try {
          const off = reset ? 0 : logModal.offset;
          const d = await api(`/api/jobs/${logModal.jid}/log?offset=${off}`);
          if (reset) logModal.text = d.text || '';
          else if (d.text) logModal.text += d.text;
          logModal.offset = d.offset || 0;
          if (logModal.autoScroll) {
            await nextTick();
            if (logBoxRef.value) logBoxRef.value.scrollTop = logBoxRef.value.scrollHeight;
          }
        } catch (_) { /* ignore */ }
      }

      function openJobLog(jid) {
        logModal.open = true;
        logModal.jid = jid;
        logModal.text = '';
        logModal.offset = 0;
        fetchLogChunk(true);
        clearInterval(logTimer);
        logTimer = setInterval(() => fetchLogChunk(false), 1500);
      }

      function closeJobLog() {
        logModal.open = false;
        clearInterval(logTimer);
      }

      // =====================================================================
      // Profiles & Custom Presets
      // =====================================================================
      const profEdit = reactive({
        id: null, name: '', data: defaultProfile(), previewCmd: '',
      });
      const presetImport = reactive({ open: false, name: '', content: '' });
      const expandedPresets = reactive({});

      function togglePresetFile(path) {
        expandedPresets[path] = !expandedPresets[path];
      }

      async function loadProfiles() {
        profiles.value = await api('/api/profiles');
        if (!newJob.profileId && profiles.value.length) {
          newJob.profileId = profiles.value[0].id;
          newJob.profile = clone(profiles.value[0].data);
        }
        if (!profEdit.id && profiles.value.length) {
          selectProfile(profiles.value[0]);
        }
      }

      async function loadPresets(refresh = false) {
        presets.value = await api('/api/presets?refresh=' + (refresh ? 1 : 0));
        customPresets.value = await api('/api/presets/custom');
      }

      function selectProfile(p) {
        profEdit.id = p.id;
        profEdit.name = p.name;
        profEdit.data = clone(p.data);
        refreshProfilePreview();
      }

      function createNewProfile() {
        profEdit.id = null;
        profEdit.name = t('new_profile');
        profEdit.data = defaultProfile();
        refreshProfilePreview();
      }

      function duplicateProfile() {
        profEdit.id = null;
        profEdit.name = profEdit.name + ' (Copy)';
      }

      async function saveProfile() {
        if (!profEdit.name.trim()) return;
        try {
          let saved;
          if (profEdit.id) {
            saved = await api('/api/profiles/' + profEdit.id, {
              method: 'PUT', body: { name: profEdit.name, data: profEdit.data },
            });
          } else {
            saved = await api('/api/profiles', {
              method: 'POST', body: { name: profEdit.name, data: profEdit.data },
            });
          }
          await loadProfiles();
          selectProfile(saved);
          toast(t('profile_saved'));
        } catch (e) { toast(e.message, 'err'); }
      }

      async function removeProfile(pid) {
        if (!confirm(t('confirm_delete'))) return;
        try {
          await api('/api/profiles/' + pid, { method: 'DELETE' });
          profEdit.id = null;
          await loadProfiles();
          toast(t('deleted'));
        } catch (e) { toast(e.message, 'err'); }
      }

      async function refreshProfilePreview() {
        try {
          const d = await api('/api/profiles/preview', {
            method: 'POST', body: { profile: profEdit.data },
          });
          profEdit.previewCmd = d.command;
        } catch (e) {
          profEdit.previewCmd = '# ' + e.message;
        }
      }

      function onPickLocalPresetJson(ev) {
        const file = ev.target.files && ev.target.files[0];
        if (!file) return;
        if (!presetImport.name) presetImport.name = file.name.replace(/\.json$/i, '');
        const reader = new FileReader();
        reader.onload = () => { presetImport.content = String(reader.result || ''); };
        reader.readAsText(file, 'utf-8');
        ev.target.value = '';
      }

      async function submitPresetImport() {
        try {
          await api('/api/presets/custom', {
            method: 'POST',
            body: { name: presetImport.name || 'custom', content: presetImport.content },
          });
          presetImport.open = false;
          presetImport.name = '';
          presetImport.content = '';
          await loadPresets(true);
          toast(t('imported'));
        } catch (e) { toast(e.message, 'err'); }
      }

      async function deleteCustomPreset(file) {
        if (!confirm(t('confirm_delete'))) return;
        try {
          await api('/api/presets/custom/' + encodeURIComponent(file), { method: 'DELETE' });
          await loadPresets(true);
          toast(t('deleted'));
        } catch (e) { toast(e.message, 'err'); }
      }

      // =====================================================================
      // Watch Folders
      // =====================================================================
      const watchRules = ref([]);
      const ruleModal = reactive({
        open: false,
        id: null,
        name: '',
        enabled: true,
        data: {
          watch_dir: '/watch',
          recursive: true,
          extensions: '',
          stable_seconds: 60,
          process_existing: false,
          profile_id: '',
          output: defaultOutput('/output'),
        },
      });

      async function loadWatchRules() {
        watchRules.value = await api('/api/watch');
      }

      function openNewRule() {
        const defWatch = env.default_watch || (env.browse_roots.includes('/watch') ? '/watch' : (env.browse_roots[0] || '/watch'));
        ruleModal.id = null;
        ruleModal.name = 'Watch ' + basename(defWatch || 'watch');
        ruleModal.enabled = true;
        ruleModal.data = {
          watch_dir: defWatch,
          recursive: true,
          extensions: '',
          stable_seconds: 60,
          process_existing: false,
          profile_id: profiles.value[0] ? profiles.value[0].id : '',
          output: defaultOutput(env.default_output),
        };
        ruleModal.open = true;
      }

      function openEditRule(r) {
        ruleModal.id = r.id;
        ruleModal.name = r.name;
        ruleModal.enabled = r.enabled;
        ruleModal.data = Object.assign({
          watch_dir: '', recursive: true, extensions: '', stable_seconds: 60,
          process_existing: false, profile_id: '', output: defaultOutput(env.default_output),
        }, clone(r.data));
        ruleModal.data.output = Object.assign(defaultOutput(env.default_output), ruleModal.data.output || {});
        ruleModal.open = true;
      }

      async function saveRule() {
        if (!ruleModal.data.profile_id) {
          toast(t('watch_profile_required'), 'err');
          return;
        }
        try {
          const body = { name: ruleModal.name, enabled: ruleModal.enabled, data: ruleModal.data };
          if (ruleModal.id) {
            await api('/api/watch/' + ruleModal.id, { method: 'PUT', body });
          } else {
            await api('/api/watch', { method: 'POST', body });
          }
          ruleModal.open = false;
          await loadWatchRules();
          toast(t('saved'));
        } catch (e) { toast(e.message, 'err'); }
      }

      async function toggleRuleEnabled(r) {
        try {
          await api('/api/watch/' + r.id, {
            method: 'PUT', body: { name: r.name, enabled: !r.enabled, data: r.data },
          });
          await loadWatchRules();
        } catch (e) { toast(e.message, 'err'); }
      }

      async function deleteRule(rid) {
        if (!confirm(t('confirm_delete'))) return;
        try {
          await api('/api/watch/' + rid, { method: 'DELETE' });
          await loadWatchRules();
          toast(t('deleted'));
        } catch (e) { toast(e.message, 'err'); }
      }

      async function scanRuleNow(rid) {
        try {
          const d = await api(`/api/watch/${rid}/scan`, { method: 'POST' });
          toast(t('scan_added', { n: d.added }));
          await loadWatchRules();
          await fetchState();
        } catch (e) { toast(e.message, 'err'); }
      }

      async function resetRuleSeen(rid) {
        if (!confirm(t('confirm_reset_seen'))) return;
        try {
          await api(`/api/watch/${rid}/reset`, { method: 'POST' });
          await loadWatchRules();
          toast(t('saved'));
        } catch (e) { toast(e.message, 'err'); }
      }

      function profileNameById(pid) {
        const p = profiles.value.find((x) => x.id === Number(pid));
        return p ? p.name : '#' + pid;
      }

      // =====================================================================
      // Settings & Notifications
      // =====================================================================
      const settingsForm = reactive({
        watch_interval: 30,
        video_extensions: '',
        exclude_extensions: '',
        history_keep_days: 0,
        notify: {
          on_success: false, on_failure: true, on_queue_done: true,
          bark_url: '', telegram_token: '', telegram_chat_id: '',
          wecom_webhook: '', serverchan_key: '', webhook_url: '',
        },
      });
      const dirForm = reactive({
        storage_roots: [],
        output_dir: '',
        watch_dir: '',
        mount_roots: [],
        setup_completed: true,
        create_missing: true,
        saving: false,
      });
      const setupModal = reactive({ open: false });
      const notifyTestResult = ref(null);

      function addStorageRoot() {
        const def = dirForm.mount_roots[0] || '';
        dirForm.storage_roots.push(def);
      }

      function removeStorageRoot(idx) {
        if (dirForm.storage_roots.length <= 1) return;
        dirForm.storage_roots.splice(idx, 1);
      }

      function pickStorageRoot(idx) {
        openDirPicker(dirForm.storage_roots[idx] || '', (p) => {
          dirForm.storage_roots[idx] = p;
        }, true);
      }

      function pickDirFormField(field) {
        openDirPicker(dirForm[field] || '', (p) => {
          dirForm[field] = p;
        }, true);
      }

      function openSetupWizard() {
        setupModal.open = true;
      }

      async function skipSetupWizard() {
        try {
          await api('/api/setup/skip', { method: 'POST' });
          dirForm.setup_completed = true;
          setupModal.open = false;
        } catch (e) { toast(e.message, 'err'); }
      }

      async function saveDirs(fromWizard) {
        dirForm.saving = true;
        try {
          const cleaned = dirForm.storage_roots.map((x) => String(x || '').trim()).filter(Boolean);
          await api('/api/dirs', {
            method: 'PUT',
            body: {
              storage_roots: cleaned,
              output_dir: dirForm.output_dir,
              watch_dir: dirForm.watch_dir,
              create_missing: dirForm.create_missing,
              setup_completed: true,
            },
          });
          await loadSettings();
          newJob.output.output_dir = env.default_output || '/output';
          await browseTo((dirForm.storage_roots[0]) || env.browse_roots[0] || '', true);
          if (fromWizard) setupModal.open = false;
          toast(t('saved'));
        } catch (e) {
          toast(e.message, 'err');
        } finally {
          dirForm.saving = false;
        }
      }

      async function loadSettings() {
        const d = await api('/api/settings');
        Object.assign(env, d.env || {});
        const s = d.settings || {};
        settingsForm.watch_interval = s.watch_interval ?? 30;
        settingsForm.video_extensions = s.video_extensions || '';
        settingsForm.exclude_extensions = s.exclude_extensions || '';
        settingsForm.history_keep_days = s.history_keep_days ?? 0;
        Object.assign(settingsForm.notify, s.notify || {});
        const dc = d.dirs || {};
        dirForm.storage_roots = (dc.storage_roots && dc.storage_roots.length) ? dc.storage_roots.slice() : [''];
        dirForm.output_dir = dc.output_dir || env.default_output || '';
        dirForm.watch_dir = dc.watch_dir || '';
        dirForm.mount_roots = dc.mount_roots || env.mount_roots || [];
        dirForm.setup_completed = !!dc.setup_completed;
        disks.value = await api('/api/system/disks');
      }

      async function saveSettings() {
        try {
          await api('/api/settings', { method: 'PUT', body: settingsForm });
          toast(t('saved'));
        } catch (e) { toast(e.message, 'err'); }
      }

      async function testNotify() {
        notifyTestResult.value = null;
        try {
          notifyTestResult.value = await api('/api/notify/test', {
            method: 'POST', body: { notify: settingsForm.notify },
          });
        } catch (e) { toast(e.message, 'err'); }
      }

      // =====================================================================
      // Clipboard & Auth Lifecycle
      // =====================================================================
      async function copyText(text) {
        if (!text) return;
        try {
          await navigator.clipboard.writeText(text);
          toast(t('copied'));
        } catch (_) {
          const ta = document.createElement('textarea');
          ta.value = text;
          document.body.appendChild(ta);
          ta.select();
          document.execCommand('copy');
          document.body.removeChild(ta);
          toast(t('copied'));
        }
      }

      async function bootstrapApp() {
        api('/api/capabilities').then((c) => Object.assign(caps, c)).catch(() => {});
        await Promise.all([
          fetchState(),
          loadSettings(),
        ]);
        newJob.output.output_dir = env.default_output || '/output';
        if (!dirForm.setup_completed) {
          setupModal.open = true;
        }
        await Promise.all([
          loadProfiles(),
          loadPresets(false),
          loadWatchRules(),
          browseTo(env.browse_roots[0] || '', true),
        ]);
      }

      async function doLogin() {
        loginForm.busy = true;
        loginForm.error = '';
        try {
          await api('/api/login', {
            method: 'POST',
            body: { password: loginForm.password, remember: loginForm.remember },
          });
          loginForm.password = '';
          auth.authenticated = true;
          await bootstrapApp();
        } catch (e) {
          loginForm.error = e.message === 'wrong password' ? t('wrong_password') : e.message;
        } finally {
          loginForm.busy = false;
        }
      }

      async function doLogout() {
        await api('/api/logout', { method: 'POST' }).catch(() => {});
        auth.authenticated = false;
      }

      watch(view, (v) => {
        if (v === 'history') loadHistory();
        if (v === 'watch') loadWatchRules();
        if (v === 'settings') loadSettings();
        if (v === 'profiles') refreshProfilePreview();
      });

      onMounted(async () => {
        document.title = t('app_title');
        try {
          const a = await api('/api/auth');
          auth.enabled = a.enabled;
          auth.authenticated = a.authenticated;
        } catch (_) { /* ignore */ }
        auth.ready = true;
        if (auth.authenticated) {
          await bootstrapApp();
        }
        setInterval(() => {
          if (auth.authenticated) fetchState();
        }, 1500);
      });

      return {
        lang, theme, themeMode, t, setLang, toggleLang, toggleTheme, setThemeMode, toasts,
        auth, loginForm, doLogin, doLogout,
        view, state, rkmppTooltip, caps, encOpts, presets, customPresets, profiles, env, disks,
        runningJobs, queuedJobs, activeCount, batchOverview,
        loadEncOpts, queueAction, jobAction,
        // Add jobs & browser
        browser, filteredEntries, breadcrumbs, browseTo, isSelected, toggleSelect, onRowClick,
        selectAllVideos, clearSelection, createNewFolder, toggleSortDir, scanVisibleSpecs, stopScanSpecs,
        newJob, newJobSummary, onNewJobProfileChange, onNewJobPresetChange, refreshNewJobPreview, saveInlineAsProfile, submitJobs,
        mediaModal, scanMedia,
        dirPicker, loadPickerDir, openDirPicker, confirmDirPicker,
        // History & modals
        history, loadHistory, setHistoryDatePreset, resetHistoryFilters, deleteHistoryJob, clearHistory, compressionRatio,
        previewModal, openVideoPreview, closeVideoPreview,
        detailModal, openJobDetail,
        logModal, logBoxRef, openJobLog, closeJobLog,
        // Profiles & presets
        profEdit, selectProfile, createNewProfile, duplicateProfile, saveProfile, removeProfile,
        refreshProfilePreview, presetImport, onPickLocalPresetJson, submitPresetImport, deleteCustomPreset,
        expandedPresets, togglePresetFile,
        // Watch folders
        watchRules, ruleModal, openNewRule, openEditRule, saveRule, toggleRuleEnabled,
        deleteRule, scanRuleNow, resetRuleSeen, profileNameById,
        // Settings & Directory Management
        settingsForm, saveSettings, testNotify, notifyTestResult,
        dirForm, setupModal, addStorageRoot, removeStorageRoot, pickStorageRoot,
        pickDirFormField, saveDirs, skipSetupWizard, openSetupWizard,
        // Formatters
        formatBytes, formatDuration, formatTime, basename, formatCodec, formatFps, copyText,
      };
    },
  });

  app.component('output-editor', OutputEditor);
  app.component('profile-editor', ProfileEditor);
  app.mount('#app');
})();
