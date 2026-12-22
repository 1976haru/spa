(() => {
  const trustedOrigin = 'http://127.0.0.1:8081';
  if (location.origin !== trustedOrigin) return;
  window.addEventListener('message', event => {
    const message = event.data;
    if (event.source !== window || event.origin !== trustedOrigin || message?.source !== 'shopsource-studio-ui') return;
    if (message.type === 'campaign-command' && /^(?:LC|AC)_[a-f0-9]{20}$/i.test(message.campaignId || '')) {
      chrome.runtime.sendMessage({type:'shopsource-campaign-command',campaignId:message.campaignId,action:message.action || 'RESUME'}, response => {
        const error = chrome.runtime.lastError;
        window.postMessage({source:'shopsource-capture-extension',type:'campaign-command-result',ok:!error && response?.ok !== false,error:error?.message || response?.error || ''},trustedOrigin);
      });
      return;
    }
    if (message.type === 'pair' && /^[A-Za-z0-9_-]{20,64}$/.test(message.code || '')) {
      chrome.runtime.sendMessage({type:'shopsource-pair',code:message.code}, response => {
        const error = chrome.runtime.lastError;
        window.postMessage({source:'shopsource-capture-extension',type:'pair-result',ok:!error && response?.ok === true,error:error?.message || response?.error || ''},trustedOrigin);
      });
      return;
    }
    if (typeof message.runId !== 'string' || !/^BB_[a-f0-9]{20}$/i.test(message.runId)) return;
    const workerActions = {'worker-show':'show','worker-close':'close','worker-status':'status'};
    const isBatchNext = message.type === 'batch-open-next';
    const action = workerActions[message.type];
    if (!isBatchNext && !action) return;
    const runtimeMessage = isBatchNext
      ? {type:'shopsource-batch-next',runId:message.runId}
      : {type:'shopsource-worker-command',runId:message.runId,action,force:message.force === true};
    chrome.runtime.sendMessage(runtimeMessage,response => {
      const error = chrome.runtime.lastError;
      window.postMessage({source:'shopsource-capture-extension',type:isBatchNext?'batch-open-result':'worker-command-result',requestId:message.requestId || '',action,ok:!error && response?.ok !== false,error:error?.message || response?.error || '',exists:response?.exists,closed:response?.closed},trustedOrigin);
    });
  });
})();
