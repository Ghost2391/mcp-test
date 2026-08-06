(function () {
  var serverId = document.body.getAttribute('data-server');
  var state = { tools: [], resources: [], templates: [], prompts: [] };

  var $ = function (sel) { return document.querySelector(sel); };
  function status(text, cls) {
    var bar = $('#statusbar');
    bar.className = 'statusbar ' + (cls || 'disconnected');
    bar.textContent = text;
  }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function jsonStr(v) {
    try { return JSON.stringify(v, null, 2); } catch (e) { return String(v); }
  }
  function showModal(title, innerHTML) {
    $('#modal-title').textContent = title;
    $('#modal-body').innerHTML = innerHTML;
    $('#modal').classList.remove('hidden');
  }
  function closeModal() { $('#modal').classList.add('hidden'); }
  $('#modal-close').addEventListener('click', closeModal);
  $('#modal').addEventListener('click', function (e) { if (e.target === this) closeModal(); });

  // tabs
  document.querySelectorAll('.tab').forEach(function (t) {
    t.addEventListener('click', function () {
      document.querySelectorAll('.tab').forEach(function (x) { x.classList.remove('active'); });
      document.querySelectorAll('.tabpane').forEach(function (x) { x.classList.remove('active'); });
      t.classList.add('active');
      var pane = t.getAttribute('data-tab');
      $('#tools').classList.toggle('active', pane === 'tools');
      $('#resources').classList.toggle('active', pane === 'resources');
      $('#prompts').classList.toggle('active', pane === 'prompts');
      $('#log').classList.toggle('active', pane === 'log');
    });
  });

  function loadData() {
    return fetch('/servers/' + serverId + '/data').then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    });
  }

  function refresh() {
    loadData().then(function (data) {
      state.tools = data.tools || [];
      state.resources = data.resources || [];
      state.prompts = data.prompts || [];
      state.toolsError = data.toolsError || '';
      state.resourcesError = data.resourcesError || '';
      state.promptsError = data.promptsError || '';
      renderInfo(data);
      renderCaps(data.capabilities || {});
      renderTools();
      renderResources(data.resourceTemplates || []);
      renderPrompts();
      renderLog(data.log || []);
      if (data.connected) {
        statusConnected(true);
      }
    }).catch(function (e) {
      status('加载失败: ' + e.message, 'error');
    });
  }

  function statusConnected(on) {
    $('#connect').disabled = on;
    $('#disconnect').disabled = !on;
  }

  function renderInfo(data) {
    var info = data.serverInfo || {};
    $('#serverInfo').textContent =
      (info.name ? info.name : '(未知)') + ' ' + (info.version || '');
  }

  function renderCaps(caps) {
    document.querySelectorAll('.cap').forEach(function (c) {
      var cap = c.textContent;
      if (caps[cap]) c.classList.remove('off'); else c.classList.add('off');
    });
  }

  function renderLog(log) {
    if (!log || !log.length) {
      $('#logArea').innerHTML = '<pre class="mute">（暂无消息，先连接并调用工具）</pre>';
      return;
    }
    var html = log.map(function (e) {
      var dir = e.direction === 'send' ? 'log-send' : 'log-recv';
      var head = (e.direction === 'send' ? '→' : '←') + ' #' + e.id + ' ' + (e.method || 'response');
      return '<div class="' + dir + '">' + esc(head) + '\n' + esc(jsonStr(e.message)) + '\n\n</div>';
    }).join('');
    $('#logArea').innerHTML = '<pre>' + html + '</pre>';
  }

  function sendToolCall(name) {
    var t = state.tools.find(function (x) { return x.name === name; }) || {};
    var inputs = (t.inputSchema && t.inputSchema.properties) || {};
    var keys = Object.keys(inputs);
    if (!keys.length) {
      doCall(name, {});
      return;
    }
    var html = '<form id="arg-form" class="args-grid">';
    keys.forEach(function (k) {
      var pdef = inputs[k] || {};
      var required = (t.inputSchema.required || []).indexOf(k) >= 0;
      html += '<div class="arg-field"><label>' + esc(k) + (required ? ' *' : '') +
        '</label><input name="' + esc(k) + '" data-key="' + esc(k) +
        '" data-type="' + (pdef.type || 'string') +
        '" placeholder="' + esc(pdef.type || 'string') + '"></div>';
    });
    html += '</form><div class="actions"><button class="btn primary" id="arg-run">调用</button></div>';
    showModal(name, '<div class="muted">' + esc(t.description || '') + '</div>' + html);

    $('#arg-run').addEventListener('click', function () {
      var args = {};
      document.querySelectorAll('#arg-form input').forEach(function (inp) {
        var v = inp.value.trim();
        if (!v) return;
        var t2 = inp.getAttribute('data-type');
        var val;
        try {
          if (t2 === 'number' || t2 === 'integer') { val = Number(v); }
          else if (t2 === 'boolean') { val = v === 'true'; }
          else if (t2 === 'object' || t2 === 'array') { val = JSON.parse(v); }
          else { val = v; }
        } catch (e) { val = v; }
        args[inp.getAttribute('data-key')] = val;
      });
      doCallTool(name, args);
    });
  }

  function doCallTool(name, args) {
    closeModal();
    fetch('/api/servers/' + serverId + '/tools/call', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: name, arguments: args })
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (d.error) { status('工具错误: ' + d.error, 'error'); }
      var out = d.result ? d.result.content : [];
      var text = out.map(function (c) { return c.text || jsonStr(c); }).join('\n');
      showModal('结果: ' + name, '<div class="result"><pre>' + esc(text || jsonStr(d)) + '</pre></div>');
      refresh();
    }).catch(function (e) { status('请求失败: ' + e.message, 'error'); });
  }

  function readResource(uri) {
    fetch('/api/servers/' + serverId + '/resources/read?uri=' + encodeURIComponent(uri))
      .then(function (r) { return r.json(); }).then(function (d) {
        if (d.error) { status('资源错误: ' + d.error, 'error'); return; }
        var text = (d.contents || []).map(function (c) { return c.text != null ? c.text : jsonStr(c); }).join('\n');
        showModal('资源: ' + uri, '<div class="result"><pre>' + esc(text) + '</pre></div>');
      }).catch(function (e) { status('请求失败: ' + e.message, 'error'); });
  }

  function getPrompt(name) {
    var p = state.prompts.find(function (x) { return x.name === name; }) || {};
    var args = (p.arguments || {}).map ? p.arguments : Object.keys(p.arguments || {}).map(function (k) {
      return Object.assign({ name: k }, (p.arguments || {})[k]);
    });
    var html = '<div class="muted">' + esc(p.description || '') + '</div>';
    if (args.length) {
      html += '<form id="prompt-form" class="args-grid">';
      args.forEach(function (a) {
        html += '<div class="arg-field"><label>' + esc(a.name) +
          '<input type="text" data-key="' + esc(a.name) + '" data-req="' + (a.required ? 1 : 0) + '"></label></div>';
      });
      html += '</form>';
    }
    html += '<div class="actions"><button class="btn primary" id="prompt-run">获取</button></div>';
    showModal('提示词: ' + name, html);
    $('#prompt-run').addEventListener('click', function () {
      var pargs = {};
      document.querySelectorAll('#prompt-form input').forEach(function (inp) {
        pargs[inp.getAttribute('data-key')] = inp.value;
      });
      fetch('/api/servers/' + serverId + '/prompts/get', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name, arguments: pargs })
      }).then(function (r) { return r.json(); }).then(function (d) {
        if (d.error) { status('提示词错误: ' + d.error, 'error'); return; }
        closeModal();
        var msgs = (d.result.messages || []).map(function (m) {
          var c = m.content || {};
          return (m.role ? m.role + ': ' : '') + (c.text != null ? c.text : jsonStr(c));
        }).join('\n');
        showModal('提示词: ' + name, '<div class="result"><pre>' + esc(msgs || jsonStr(d.result)) + '</pre></div>');
        refresh();
      }).catch(function (e) { status('请求失败: ' + e.message, 'error'); });
    });
  }

  // renderers
  function renderTools() {
    var el = $('#toolEmpty');
    if (!state.tools.length) {
      if (state.toolsError) {
        el.innerHTML = '<div class="item err"><b>工具列表获取失败（服务器返回错误）</b><pre>' +
          esc(state.toolsError) + '</pre></div>';
      } else {
        el.innerHTML = '<div class="muted empty">该服务器没有提供工具。</div>';
      }
      return;
    }
    el.innerHTML = state.tools.map(function (t) {
      return '<div class="item"><div class="item-head"><span class="item-title">' + esc(t.name) +
        '</span><button class="btn primary" data-tool="' + esc(t.name) + '">调用</button></div>' +
        (t.description ? '<div class="item-desc">' + esc(t.description) + '</div>' : '') +
        '<div class="item-meta">' + esc(jsonStr(t.inputSchema || {})) + '</div></div>';
    }).join('');
    el.querySelectorAll('[data-tool]').forEach(function (b) {
      b.addEventListener('click', function () { sendToolCall(b.getAttribute('data-tool')); });
    });
  }

  function renderResources(templates) {
    var el = $('#resourceList');
    var li = '', tpl = '';
    li = state.resources.map(function (r) {
      return '<div class="item"><div class="item-head"><span class="mono">' + esc(r.uri) +
        '</span><button class="btn" data-res="' + esc(r.uri) + '">读取</button></div>' +
        (r.name ? '<div class="item-desc">' + esc(r.name) + (r.description ? ' — ' + esc(r.description) : '') + '</div>' : '') +
        '</div>';
    }).join('');
    tpl = templates.map(function (t) {
      return '<div class="item"><div class="mono">' + esc(t.uriTemplate) + '</div>' +
        (t.name ? '<div class="item-desc">' + esc(t.name) + (t.description ? ' — ' + esc(t.description) : '') + '</div>' : '') +
        '</div>';
    }).join('');
    el.innerHTML =
      (state.resourcesError ? '<div class="item err"><b>资源列表获取失败</b><pre>' + esc(state.resourcesError) + '</pre></div>' : '') +
      '<div class="muted">资源</div>' + (li || '<div class="muted empty">无静态资源（标准下为 uri 列表）。</div>') +
      (tpl ? '<div class="muted" style="margin-top:16px">资源模板</div>' + tpl : '');
    el.querySelectorAll('[data-res]').forEach(function (b) {
      b.addEventListener('click', function () { readResource(b.getAttribute('data-res')); });
    });
  }

  function renderPrompts() {
    var el = $('#promptList');
    if (!state.prompts.length) {
      if (state.promptsError) {
        el.innerHTML = '<div class="item err"><b>提示词列表获取失败</b><pre>' + esc(state.promptsError) + '</pre></div>';
      } else {
        el.innerHTML = '<div class="muted empty">尚未提供提示词。</div>';
      }
      return;
    }
    el.innerHTML = state.prompts.map(function (p) {
      return '<div class="item"><div class="item-head"><span class="item-title">' + esc(p.name) +
        '</span><button class="btn primary" data-prompt="' + esc(p.name) + '">获取</button></div>' +
        (p.description ? '<div class="item-desc">' + esc(p.description) + '</div>' : '') +
        '<div class="item-meta">' + esc(jsonStr(p.arguments || {})) + '</div></div>';
    }).join('');
    el.querySelectorAll('[data-prompt]').forEach(function (b) {
      b.addEventListener('click', function () { getPrompt(b.getAttribute('data-prompt')); });
    });
  }

  // actions
  $('#connect').addEventListener('click', function () {
    status('连接中…');
    fetch('/api/servers/' + serverId + '/connect', { method: 'POST' })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (x) {
        if (!x.ok) { status('连接失败: ' + (x.d.detail || '未知错误'), 'error'); return; }
        status('已连接', 'connected');
        statusConnected(true);
        refresh();
      });
  });

  $('#disconnect').addEventListener('click', function () {
    fetch('/api/servers/' + serverId + '/disconnect', { method: 'POST' })
      .then(function (r) { return r.json(); })
      .then(function () {
        status('已断开');
        statusConnected(false);
        state.tools = []; state.resources = []; state.prompts = [];
        renderTools(); renderResources([]); renderPrompts();
        $('#serverInfo').textContent = '-';
      });
  });

  $('#refresh').addEventListener('click', refresh);
  refresh();
})();