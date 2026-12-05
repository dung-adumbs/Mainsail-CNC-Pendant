/* Compatibility loader. The operational interface now lives in cnc-operation.js. */
(()=>{'use strict';if(document.querySelector('script[data-cnc-operation]'))return;const script=document.createElement('script');script.src='/cnc-operation.js?v=1';script.dataset.cncOperation='true';document.head.append(script);})();
