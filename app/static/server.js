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

  // -- Offline Utilities (100% local, zero CDN/external network) --------
  function copyText(text, btn) {
    var done = function () {
      if (!btn) return;
      var orig = btn.textContent;
      btn.textContent = '✓ 已复制';
      setTimeout(function () { btn.textContent = orig; }, 1500);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(function () {
        fallbackCopy(text, done);
      });
    } else {
      fallbackCopy(text, done);
    }
  }

  function fallbackCopy(text, cb) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) {}
    document.body.removeChild(ta);
    if (cb) cb();
  }

  // Pure vanilla JSON syntax highlighter
  function highlightJson(json) {
    if (typeof json !== 'string') json = jsonStr(json);
    var safe = esc(json);
    return safe.replace(/(&quot;(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*&quot;(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+\-]?\d+)?)/g, function (match) {
      var cls = 'json-num';
      if (/^&quot;/.test(match)) {
        if (/:$/.test(match)) {
          cls = 'json-key';
        } else {
          cls = 'json-str';
        }
      } else if (/true|false/.test(match)) {
        cls = 'json-bool';
      } else if (/null/.test(match)) {
        cls = 'json-null';
      }
      return '<span class="' + cls + '">' + match + '</span>';
    });
  }

  // Pure vanilla micro-markdown parser (safe, offline)
  function renderMicroMarkdown(src) {
    if (!src) return '';
    var lines = src.split('\n');
    var html = [];
    var inCode = false;
    var codeBuf = [];
    var inList = false;
    var listType = ''; // 'ul' or 'ol'
    var inTable = false;
    var tableRows = [];
    var tableAligns = [];

    function closeList() {
      if (inList) {
        html.push(listType === 'ol' ? '</ol>' : '</ul>');
        inList = false;
        listType = '';
      }
    }

    function closeTable() {
      if (inTable && tableRows.length > 0) {
        html.push(renderMarkdownTable(tableRows, tableAligns));
        inTable = false;
        tableRows = [];
        tableAligns = [];
      }
    }

    lines.forEach(function (line) {
      // Code blocks
      if (line.trim().startsWith('```')) {
        if (inCode) {
          html.push('<pre class="code-block"><code>' + esc(codeBuf.join('\n')) + '</code></pre>');
          codeBuf = [];
          inCode = false;
        } else {
          closeList();
          closeTable();
          inCode = true;
        }
        return;
      }
      if (inCode) {
        codeBuf.push(line);
        return;
      }

      var trimmed = line.trim();
      if (!trimmed) {
        closeList();
        closeTable();
        return;
      }

      // Horizontal rule
      if (/^[-*_]{3,}\s*$/.test(trimmed)) {
        closeList();
        closeTable();
        html.push('<hr style="border:none;border-top:1px solid #ddd;margin:16px 0">');
        return;
      }

      // Table detection
      if (trimmed.startsWith('|') && trimmed.endsWith('|')) {
        // Check if this is a separator row
        if (/^\|[\s:\-|]+\|$/.test(trimmed)) {
          // Parse alignment from separator row
          var cells = trimmed.slice(1, -1).split('|');
          tableAligns = cells.map(function(cell) {
            cell = cell.trim();
            if (cell.startsWith(':') && cell.endsWith(':')) return 'center';
            if (cell.endsWith(':')) return 'right';
            return 'left';
          });
          return;
        }
        
        // Regular table row
        if (!inTable) {
          closeList();
          inTable = true;
          tableRows = [];
        }
        var cells = trimmed.slice(1, -1).split('|');
        tableRows.push(cells.map(function(c) { return c.trim(); }));
        return;
      } else if (inTable) {
        closeTable();
      }

      // Headers
      if (/^####\s+/.test(trimmed)) {
        closeList();
        html.push('<h4>' + parseInline(trimmed.replace(/^####\s+/, '')) + '</h4>');
      } else if (/^###\s+/.test(trimmed)) {
        closeList();
        html.push('<h3>' + parseInline(trimmed.replace(/^###\s+/, '')) + '</h3>');
      } else if (/^##\s+/.test(trimmed)) {
        closeList();
        html.push('<h2>' + parseInline(trimmed.replace(/^##\s+/, '')) + '</h2>');
      } else if (/^#\s+/.test(trimmed)) {
        closeList();
        html.push('<h1>' + parseInline(trimmed.replace(/^#\s+/, '')) + '</h1>');
      } else if (/^>\s+/.test(trimmed)) {
        closeList();
        html.push('<blockquote>' + parseInline(trimmed.replace(/^>\s+/, '')) + '</blockquote>');
      }
      // Unordered list
      else if (/^[-*]\s+/.test(trimmed)) {
        if (!inList || listType !== 'ul') {
          closeList();
          html.push('<ul>');
          inList = true;
          listType = 'ul';
        }
        html.push('<li>' + parseInline(trimmed.replace(/^[-*]\s+/, '')) + '</li>');
      }
      // Ordered list
      else if (/^\d+\.\s+/.test(trimmed)) {
        if (!inList || listType !== 'ol') {
          closeList();
          html.push('<ol>');
          inList = true;
          listType = 'ol';
        }
        html.push('<li>' + parseInline(trimmed.replace(/^\d+\.\s+/, '')) + '</li>');
      }
      // Paragraph
      else {
        closeList();
        html.push('<p style="margin:6px 0">' + parseInline(line) + '</p>');
      }
    });

    // Close any open blocks
    if (inCode) {
      html.push('<pre class="code-block"><code>' + esc(codeBuf.join('\n')) + '</code></pre>');
    }
    closeList();
    closeTable();

    return html.join('');
  }

  function renderMarkdownTable(rows, aligns) {
    if (rows.length === 0) return '';
    
    var html = '<table class="md-table">';
    
    // Header row
    html += '<thead><tr>';
    rows[0].forEach(function(cell, i) {
      var align = aligns[i] || 'left';
      html += '<th style="text-align:' + align + '">' + parseInline(cell) + '</th>';
    });
    html += '</tr></thead>';
    
    // Body rows (skip header)
    html += '<tbody>';
    for (var r = 1; r < rows.length; r++) {
      html += '<tr>';
      rows[r].forEach(function(cell, i) {
        var align = aligns[i] || 'left';
        html += '<td style="text-align:' + align + '">' + parseInline(cell) + '</td>';
      });
      html += '</tr>';
    }
    html += '</tbody></table>';
    
    return html;
  }

  function parseInline(str) {
    var s = esc(str);
    // inline code `foo`
    s = s.replace(/`([^`]+)`/g, '<code class="inline-code">$1</code>');
    // bold **foo**
    s = s.replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');
    // italic *foo*
    s = s.replace(/\*([^*]+)\*/g, '<i>$1</i>');
    // strikethrough ~~foo~~
    s = s.replace(/~~([^~]+)~~/g, '<del>$1</del>');
    // images ![alt](url)
    s = s.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, '<img class="mcp-img" src="$2" alt="$1" style="max-width:100%;height:auto">');
    // links [text](url)
    s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    return s;
  }

  // Call history (localStorage)
  function getHistoryKey(toolName) {
    return 'mcp_hist_' + serverId + '_' + toolName;
  }
  function getToolHistory(toolName) {
    try {
      var raw = localStorage.getItem(getHistoryKey(toolName));
      return raw ? JSON.parse(raw) : [];
    } catch (e) { return []; }
  }
  function saveToolHistory(toolName, args) {
    try {
      var list = getToolHistory(toolName);
      // Remove duplicate
      var filtered = list.filter(function (item) {
        return JSON.stringify(item.args) !== JSON.stringify(args);
      });
      filtered.unshift({ t: Date.now(), args: args });
      if (filtered.length > 8) filtered = filtered.slice(0, 8);
      localStorage.setItem(getHistoryKey(toolName), JSON.stringify(filtered));
    } catch (e) {}
  }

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

  function loadData(force) {
    var url = '/servers/' + serverId + '/data' + (force ? '?refresh=1' : '');
    return fetch(url).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    });
  }

  function refresh(force) {
    loadData(force === true).then(function (data) {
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

  function generateTemplate(schema) {
    if (!schema) return '';
    if (schema.default !== undefined) return schema.default;
    if (schema.type === 'object') {
      var obj = {};
      var props = schema.properties || {};
      Object.keys(props).forEach(function (pk) {
        obj[pk] = generateTemplate(props[pk]);
      });
      return obj;
    }
    if (schema.type === 'array') {
      if (schema.items) {
        return [generateTemplate(schema.items)];
      }
      return [];
    }
    if (schema.type === 'string') {
      if (schema.enum && schema.enum.length) return schema.enum[0];
      return '';
    }
    if (schema.type === 'number' || schema.type === 'integer') return 0;
    if (schema.type === 'boolean') return false;
    return '';
  }

  function sendToolCall(name) {
    var t = state.tools.find(function (x) { return x.name === name; }) || {};
    var inputs = (t.inputSchema && t.inputSchema.properties) || {};
    var keys = Object.keys(inputs);
    if (!keys.length) {
      doCallTool(name, {});
      return;
    }
    var historyList = getToolHistory(name);
    var histHtml = '';
    if (historyList && historyList.length) {
      histHtml += '<div class="history-bar"><span>🕒 历史调用参数</span><div>' +
        '<button type="button" class="btn-xs" id="quick-fill-last">填入上次参数</button> ' +
        '<select class="history-select" id="history-selector"><option value="">选择历史记录...</option>';
      historyList.forEach(function (h, idx) {
        var d = new Date(h.t);
        var timeStr = d.getHours() + ':' + ('0' + d.getMinutes()).slice(-2) + ':' + ('0' + d.getSeconds()).slice(-2);
        histHtml += '<option value="' + idx + '">#' + (idx + 1) + ' ' + timeStr + ' (' + esc(JSON.stringify(h.args).slice(0, 30)) + '...)</option>';
      });
      histHtml += '</select></div></div>';
    }

    var html = histHtml + '<form id="arg-form" class="args-grid">';
    keys.forEach(function (k) {
      var pdef = inputs[k] || {};
      var type = (pdef.type || 'string').toLowerCase();
      var required = (t.inputSchema.required || []).indexOf(k) >= 0;
      var isComplex = type === 'object' || type === 'array';
      var fieldClass = isComplex ? 'arg-field full-width' : 'arg-field';

      html += '<div class="' + fieldClass + '" data-field="' + esc(k) + '">';
      html += '<div class="arg-field-head">';
      html += '<label>' + esc(k) + (required ? ' <span style="color:var(--danger)">*</span>' : '') +
              ' <span class="muted" style="font-weight:normal">(' + esc(type) + ')</span></label>';

      // Toolbars
      if (isComplex) {
        html += '<div class="field-tools">' +
          '<button type="button" class="btn-xs" data-act="tpl" data-target-key="' + esc(k) + '">⚡ 填入模板</button>' +
          '<button type="button" class="btn-xs" data-act="format" data-target-key="' + esc(k) + '">🧹 格式化</button>' +
          '<button type="button" class="btn-xs" data-act="file-text" data-target-key="' + esc(k) + '">📁 导入JSON文件</button>' +
          '</div>';
      } else if (type === 'string') {
        html += '<div class="field-tools">' +
          '<button type="button" class="btn-xs" data-act="toggle-multiline" data-target-key="' + esc(k) + '" title="切换单行/多行输入框">📝 切换多行</button>' +
          '<button type="button" class="btn-xs" data-act="file-text" data-target-key="' + esc(k) + '" title="读取本地文件文本到输入框">📁 导入文本</button>' +
          '<button type="button" class="btn-xs" data-act="file-b64" data-target-key="' + esc(k) + '" title="读取为Base64编码">📁 读Base64</button>' +
          '<button type="button" class="btn-xs" data-act="file-path" data-target-key="' + esc(k) + '" title="填入文件名/路径">📁 填入路径</button>' +
          '</div>';
      }
      html += '</div>';

      if (pdef.description) {
        html += '<div class="arg-field-desc">' + esc(pdef.description) + '</div>';
      }

      if (isComplex) {
        var placeholder = type === 'array' ? '[\n  "项1",\n  "项2"\n]' : '{\n  "key": "value"\n}';
        html += '<textarea class="arg-input" name="' + esc(k) + '" data-key="' + esc(k) + '" data-type="' + esc(type) +
                '" placeholder="' + esc(placeholder) + '"></textarea>';
      } else if (type === 'boolean') {
        html += '<select class="arg-input" name="' + esc(k) + '" data-key="' + esc(k) + '" data-type="boolean">' +
                '<option value="">(空/未设置)</option>' +
                '<option value="true">true</option>' +
                '<option value="false">false</option></select>';
      } else if (type === 'number' || type === 'integer') {
        html += '<input class="arg-input" type="number" step="' + (type === 'integer' ? '1' : 'any') + '" name="' + esc(k) +
                '" data-key="' + esc(k) + '" data-type="' + esc(type) + '" placeholder="' + esc(type) + '">';
      } else {
        html += '<input class="arg-input" type="text" name="' + esc(k) + '" data-key="' + esc(k) +
                '" data-type="string" placeholder="' + esc(pdef.description || 'string') + '">';
      }
      html += '<div class="arg-err-msg" id="err-' + esc(k) + '"></div>';
      html += '</div>';
    });
    html += '<input type="file" id="modal-file-picker" style="display:none">';
    html += '</form><div class="actions"><button class="btn primary" id="arg-run">调用</button></div>';
    showModal('调用工具: ' + name, (t.description ? '<div class="muted" style="margin-bottom:12px">' + esc(t.description) + '</div>' : '') + html);

    // Bind action buttons
    var filePicker = $('#modal-file-picker');
    var currentFileTarget = null;
    var currentFileMode = 'text';

    filePicker.addEventListener('change', function () {
      var file = filePicker.files && filePicker.files[0];
      if (!file || !currentFileTarget) return;

      if (currentFileMode === 'path') {
        currentFileTarget.value = file.name;
        filePicker.value = '';
        return;
      }

      var reader = new FileReader();
      if (currentFileMode === 'b64') {
        reader.onload = function (e) {
          var res = e.target.result;
          var b64 = res.indexOf(',') >= 0 ? res.split(',')[1] : res;
          currentFileTarget.value = b64;
          filePicker.value = '';
        };
        reader.readAsDataURL(file);
      } else {
        reader.onload = function (e) {
          currentFileTarget.value = e.target.result;
          filePicker.value = '';
        };
        reader.readAsText(file);
      }
    });

    document.querySelectorAll('#arg-form [data-act]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var act = btn.getAttribute('data-act');
        var key = btn.getAttribute('data-target-key') || btn.getAttribute('data-key');
        var inputEl = document.querySelector('#arg-form .arg-input[data-key="' + key + '"]');
        if (!inputEl) return;

        if (act === 'tpl') {
          var schema = inputs[key] || {};
          var tpl = generateTemplate(schema);
          inputEl.value = JSON.stringify(tpl, null, 2);
        } else if (act === 'format') {
          var raw = inputEl.value.trim();
          if (!raw) return;
          try {
            var parsed = JSON.parse(raw);
            inputEl.value = JSON.stringify(parsed, null, 2);
            var errEl = $('#err-' + key);
            if (errEl) errEl.textContent = '';
          } catch (e) {
            var errEl = $('#err-' + key);
            if (errEl) errEl.textContent = 'JSON 语法错误: ' + e.message;
          }
        } else if (act === 'toggle-multiline') {
          var fieldContainer = inputEl.closest('.arg-field');
          var currentVal = inputEl.value;
          var isTextArea = inputEl.tagName.toLowerCase() === 'textarea';
          var replacement;

          if (isTextArea) {
            // 切回单行 input
            replacement = document.createElement('input');
            replacement.type = 'text';
            replacement.className = 'arg-input';
            replacement.name = key;
            replacement.setAttribute('data-key', key);
            replacement.setAttribute('data-type', 'string');
            replacement.placeholder = inputEl.placeholder || 'string';
            replacement.value = currentVal;
            if (fieldContainer) fieldContainer.classList.remove('full-width');
            btn.textContent = '📝 切换多行';
          } else {
            // 切换为多行 textarea
            replacement = document.createElement('textarea');
            replacement.className = 'arg-input';
            replacement.name = key;
            replacement.setAttribute('data-key', key);
            replacement.setAttribute('data-type', 'string');
            replacement.placeholder = inputEl.placeholder || '多行文本内容…';
            replacement.value = currentVal;
            if (fieldContainer) fieldContainer.classList.add('full-width');
            btn.textContent = '📝 切换单行';
          }

          inputEl.parentNode.replaceChild(replacement, inputEl);
        } else if (act === 'file-text') {
          currentFileTarget = inputEl;
          currentFileMode = 'text';
          filePicker.value = '';
          filePicker.click();
        } else if (act === 'file-b64') {
          currentFileTarget = inputEl;
          currentFileMode = 'b64';
          filePicker.value = '';
          filePicker.click();
        } else if (act === 'file-path') {
          currentFileTarget = inputEl;
          currentFileMode = 'path';
          filePicker.value = '';
          filePicker.click();
        }
      });
    });

    // Quick fill history handler
    var fillArgs = function (savedArgs) {
      if (!savedArgs) return;
      document.querySelectorAll('#arg-form .arg-input').forEach(function (inp) {
        var k = inp.getAttribute('data-key');
        if (savedArgs[k] !== undefined) {
          var val = savedArgs[k];
          if (typeof val === 'object' && val !== null) {
            inp.value = JSON.stringify(val, null, 2);
          } else {
            inp.value = String(val);
          }
        }
      });
    };

    var btnQuickLast = $('#quick-fill-last');
    if (btnQuickLast) {
      btnQuickLast.addEventListener('click', function () {
        if (historyList && historyList.length) fillArgs(historyList[0].args);
      });
    }
    var selHistory = $('#history-selector');
    if (selHistory) {
      selHistory.addEventListener('change', function () {
        var idx = selHistory.value;
        if (idx !== '' && historyList && historyList[idx]) {
          fillArgs(historyList[idx].args);
        }
      });
    }

    $('#arg-run').addEventListener('click', function () {
      var args = {};
      var hasError = false;

      // Clear all previous errors
      document.querySelectorAll('.arg-err-msg').forEach(function (el) { el.textContent = ''; });

      document.querySelectorAll('#arg-form .arg-input').forEach(function (inp) {
        var k = inp.getAttribute('data-key');
        var t2 = inp.getAttribute('data-type');
        var v = inp.value.trim();
        var pdef = inputs[k] || {};
        var isReq = (Array.isArray(t.inputSchema.required) && t.inputSchema.required.indexOf(k) >= 0) || pdef.required === true;

        if (!v) {
          if (isReq) {
            var errEl = $('#err-' + k);
            if (errEl) errEl.textContent = '此参数为必填项';
            hasError = true;
          }
          return;
        }

        var val;
        try {
          if (t2 === 'number' || t2 === 'integer') {
            val = Number(v);
            if (isNaN(val)) {
              var errEl = $('#err-' + k);
              if (errEl) errEl.textContent = '请输入有效的数值';
              hasError = true;
              return;
            }
          } else if (t2 === 'boolean') {
            val = v === 'true';
          } else if (t2 === 'object' || t2 === 'array') {
            try {
              val = JSON.parse(v);
            } catch (err) {
              var errEl = $('#err-' + k);
              if (errEl) errEl.textContent = 'JSON 格式错误: ' + err.message;
              hasError = true;
              return;
            }
          } else {
            val = v;
          }
        } catch (e) {
          val = v;
        }
        args[k] = val;
      });

      if (hasError) return;
      doCallTool(name, args);
    });
  }

  function doCallTool(name, args) {
    closeModal();
    status('正在执行工具 ' + name + '…');
    fetch('/api/servers/' + serverId + '/tools/call', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: name, arguments: args })
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (d.error) {
        status('工具执行错误: ' + d.error, 'error');
      } else {
        status('工具 ' + name + ' 执行完成', 'connected');
        // Save to call history
        saveToolHistory(name, args);
      }
      renderToolResultModal(name, args, d);
      refresh();
    }).catch(function (e) {
      status('请求失败: ' + e.message, 'error');
    });
  }

  function renderToolResultModal(name, args, data) {
    var rawJson = jsonStr(data);
    var contentItems = (data.result && data.result.content) ? data.result.content : [];

    // Plain text extraction
    var textOnly = contentItems.map(function (c) {
      return c.text != null ? c.text : jsonStr(c);
    }).join('\n') || rawJson;

    // Build cURL snippet
    var curlCmd = 'curl -X POST ' + window.location.origin + '/api/servers/' + serverId + '/tools/call \\\n' +
      '  -H "Content-Type: application/json" \\\n' +
      '  -d ' + JSON.stringify(JSON.stringify({ name: name, arguments: args }));

    // Build MCP JSON-RPC Payload
    var mcpPayload = JSON.stringify({
      jsonrpc: '2.0',
      id: 1,
      method: 'tools/call',
      params: { name: name, arguments: args }
    }, null, 2);

    // Build Rich Preview HTML (100% offline)
    var previewHtml = '';
    if (data.error) {
      previewHtml = '<div class="err" style="font-weight:600; padding:10px 0;">调用错误: ' + esc(data.error) + '</div>';
    } else if (contentItems.length) {
      contentItems.forEach(function (c, idx) {
        if (c.type === 'image' || (c.data && c.mimeType)) {
          var mime = c.mimeType || 'image/png';
          var imgSrc = 'data:' + mime + ';base64,' + c.data;
          previewHtml += '<div class="img-box">' +
            '<div style="font-size:12px;color:var(--muted);margin-bottom:4px;">图片内容 #' + (idx + 1) + ' (' + esc(mime) + ')</div>' +
            '<a href="' + imgSrc + '" target="_blank" title="点击新窗口查看原图">' +
            '<img class="mcp-img" src="' + imgSrc + '" alt="Tool Output Image">' +
            '</a></div>';
        } else if (c.type === 'text' || typeof c.text === 'string') {
          var trimmed = (c.text || '').trim();
          if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
            try {
              var parsed = JSON.parse(trimmed);
              previewHtml += '<div style="margin:8px 0;"><div style="font-size:11.5px;color:var(--muted);margin-bottom:4px;">JSON 结果：</div>' +
                '<pre style="background:#f6f8fa;padding:10px;border-radius:6px;overflow:auto;"><code>' + highlightJson(parsed) + '</code></pre></div>';
            } catch (e) {
              previewHtml += '<div class="rendered-markdown">' + renderMicroMarkdown(c.text) + '</div>';
            }
          } else {
            previewHtml += '<div class="rendered-markdown">' + renderMicroMarkdown(c.text) + '</div>';
          }
        } else {
          previewHtml += '<pre style="background:#f6f8fa;padding:10px;border-radius:6px;overflow:auto;"><code>' + highlightJson(c) + '</code></pre>';
        }
      });
    } else {
      previewHtml = '<pre style="background:#f6f8fa;padding:10px;border-radius:6px;overflow:auto;"><code>' + highlightJson(data) + '</code></pre>';
    }

    var html = '<div class="result">' +
      '<div class="result-toolbar">' +
        '<div class="view-switch">' +
          '<button type="button" class="view-btn active" id="view-rich-btn">✨ 预览</button>' +
          '<button type="button" class="view-btn" id="view-raw-btn">📄 原始数据</button>' +
        '</div>' +
        '<div class="result-actions">' +
          '<button type="button" class="btn-xs" id="copy-result-btn" title="复制返回文本">📋 复制结果</button>' +
          '<button type="button" class="btn-xs" id="copy-curl-btn" title="导出为 cURL 命令">📋 复制 cURL</button>' +
          '<button type="button" class="btn-xs" id="copy-mcp-btn" title="导出为标准 MCP JSON-RPC">📋 复制 MCP 请求</button>' +
        '</div>' +
      '</div>' +
      '<div id="preview-panel" class="rendered-preview">' + previewHtml + '</div>' +
      '<div id="raw-panel" class="hidden"><pre><code>' + esc(textOnly || rawJson) + '</code></pre></div>' +
    '</div>';

    showModal('结果: ' + name, html);

    // Event handlers for toolbar
    var viewRich = $('#view-rich-btn');
    var viewRaw = $('#view-raw-btn');
    var pnlRich = $('#preview-panel');
    var pnlRaw = $('#raw-panel');

    viewRich.addEventListener('click', function () {
      viewRich.classList.add('active');
      viewRaw.classList.remove('active');
      pnlRich.classList.remove('hidden');
      pnlRaw.classList.add('hidden');
    });
    viewRaw.addEventListener('click', function () {
      viewRaw.classList.add('active');
      viewRich.classList.remove('active');
      pnlRaw.classList.remove('hidden');
      pnlRich.classList.add('hidden');
    });

    $('#copy-result-btn').addEventListener('click', function () {
      copyText(textOnly || rawJson, this);
    });
    $('#copy-curl-btn').addEventListener('click', function () {
      copyText(curlCmd, this);
    });
    $('#copy-mcp-btn').addEventListener('click', function () {
      copyText(mcpPayload, this);
    });
  }

  function readResource(uri) {
    status('正在读取资源 ' + uri + '…');
    fetch('/api/servers/' + serverId + '/resources/read?uri=' + encodeURIComponent(uri))
      .then(function (r) { return r.json(); }).then(function (d) {
        if (d.error) { status('资源错误: ' + d.error, 'error'); return; }
        status('资源读取成功', 'connected');
        var text = (d.contents || []).map(function (c) { return c.text != null ? c.text : jsonStr(c); }).join('\n');
        var html = '<div class="result">' +
          '<div class="result-toolbar">' +
            '<span class="muted" style="font-size:12px;">URI: ' + esc(uri) + '</span>' +
            '<button type="button" class="btn-xs" id="copy-res-btn">📋 复制内容</button>' +
          '</div>' +
          '<pre>' + esc(text) + '</pre>' +
        '</div>';
        showModal('资源: ' + uri, html);
        $('#copy-res-btn').addEventListener('click', function () {
          copyText(text, this);
        });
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
        html += '<div class="arg-field"><label>' + esc(a.name) + (a.required ? ' *' : '') +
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
      var btn = $('#prompt-run');
      if (btn) { btn.disabled = true; btn.textContent = '获取中…'; }
      status('正在获取提示词 ' + name + '…');
      fetch('/api/servers/' + serverId + '/prompts/get', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name, arguments: pargs })
      }).then(function (r) { return r.json(); }).then(function (d) {
        if (btn) { btn.disabled = false; btn.textContent = '获取'; }
        if (d.error) { status('提示词错误: ' + d.error, 'error'); return; }
        closeModal();
        status('提示词获取成功', 'connected');
        var msgs = (d.result.messages || []).map(function (m) {
          var c = m.content || {};
          return (m.role ? m.role + ': ' : '') + (c.text != null ? c.text : jsonStr(c));
        }).join('\n');
        var fullText = msgs || jsonStr(d.result);
        var resHtml = '<div class="result">' +
          '<div class="result-toolbar">' +
            '<span class="muted" style="font-size:12px;">提示词: ' + esc(name) + '</span>' +
            '<button type="button" class="btn-xs" id="copy-prompt-btn">📋 复制内容</button>' +
          '</div>' +
          '<pre>' + esc(fullText) + '</pre>' +
        '</div>';
        showModal('提示词: ' + name, resHtml);
        $('#copy-prompt-btn').addEventListener('click', function () {
          copyText(fullText, this);
        });
        refresh();
      }).catch(function (e) {
        if (btn) { btn.disabled = false; btn.textContent = '获取'; }
        status('请求失败: ' + e.message, 'error');
      });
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

  $('#refresh').addEventListener('click', function () { refresh(true); });
  refresh();
})();