// The other half of "Send to padel app" in save_history.js. It runs on the app's own Import page when that
// button opened it (/import?from=knltb): it tells the MijnKNLTB tab that the app is ready, gets the file
// from that tab and gives it to the uploader, as if you had picked it yourself. You still check the preview
// and tap Import. It listens to the tab that opened this page only, and only while that shows MijnKNLTB.
(() => {
  const SITE = 'https://profiel.knltb.nl';
  const uploader = getElement(UPLOADER_ID);
  if (!window.opener) return;
  window.addEventListener('message', e => {
    if (e.origin !== SITE || e.source !== window.opener || !e.data || e.data.padelApp !== 'matches') return;
    uploader.$refs.qRef.addFiles([new File([e.data.html], e.data.name, { type: 'text/html' })]);
  });
  window.opener.postMessage({ padelApp: 'ready' }, SITE);
})();
