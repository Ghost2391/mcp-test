// index.html helpers: transport-type toggle + delete
document.querySelectorAll('input[name="transport_type"]').forEach(function (el) {
  el.addEventListener('change', function () {
    var mode = document.querySelector('input[name="transport_type"]:checked').value;
    document.querySelector('[data-mode="stdio"]').hidden = mode !== 'stdio';
    document.querySelector('[data-mode="http"]').hidden = mode !== 'http';
  });
});

document.querySelectorAll('[data-del]').forEach(function (btn) {
  btn.addEventListener('click', function () {
    var id = btn.getAttribute('data-del');
    if (!confirm('删除该服务器配置？')) return;
    fetch('/api/servers/' + encodeURIComponent(id), { method: 'DELETE' })
      .then(function (r) { return r.json(); })
      .then(function () { location.reload(); });
  });
});