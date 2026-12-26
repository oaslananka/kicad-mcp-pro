/** Small CSP-compliant browser enhancement for local device/project management. */
export const deviceProjectsClient=`"use strict";
(() => {
  document.addEventListener("click",event=>{
    const trigger=event.target instanceof Element?
      event.target.closest("button[data-open-project-dialog]"):null;
    if(trigger){
      const id=trigger.getAttribute("data-open-project-dialog");
      const dialog=id?document.getElementById(id):null;
      if(dialog instanceof HTMLDialogElement)dialog.showModal();
      return;
    }
    const close=event.target instanceof Element?
      event.target.closest("button[data-close-project-dialog]"):null;
    if(close){
      const dialog=close.closest("dialog");
      if(dialog instanceof HTMLDialogElement)dialog.close();
    }
  });
  // An open menu closes like a menu: with Escape or a click next to it.
  const openMenus=()=>document.querySelectorAll("details.menu[open]");
  document.addEventListener("click",event=>{
    for(const menu of openMenus())if(!(event.target instanceof Node&&menu.contains(event.target)))menu.open=false;
  });
  document.addEventListener("keydown",event=>{
    if(event.key!=="Escape")return;
    for(const menu of openMenus()){menu.open=false;menu.querySelector("summary")?.focus();}
  });
  document.querySelectorAll("dialog.project-action-dialog").forEach(dialog=>{
    dialog.addEventListener("click",event=>{
      if(event.target===dialog)dialog.close();
    });
  });

  // While a setup step waits for something outside this page, continue by
  // itself as soon as it is done. Never during a submit: the check rotates
  // the CSRF cookie the form is about to use.
  let submitting=false;
  const path=document.querySelector(".path[data-next-step]");
  const waitingFor=path?.getAttribute("data-next-step");
  if(["computer","reconnecting","offline","app"].includes(waitingFor)){
    const wait=waitingFor==="reconnecting"?2000:5000;
    let checksLeft=180;
    const timer=window.setInterval(async()=>{
      if(submitting||document.hidden)return;
      if(--checksLeft<0){window.clearInterval(timer);return;}
      try{
        const response=await fetch("/projects?csrf-refresh=1",{credentials:"same-origin",cache:"no-store"});
        if(!response.ok||response.redirected||submitting)return;
        const next=new DOMParser().parseFromString(await response.text(),"text/html")
          .querySelector(".path[data-next-step]")?.getAttribute("data-next-step");
        if(next&&next!==waitingFor&&!submitting)window.location.replace("/projects");
      }catch{/* Offline for a moment: the next check tries again. */}
    },wait);
  }

  // Forms are tied to a short-lived CSRF cookie. Leaving a page open for
  // five minutes must not turn the next click into an error page.
  const managedForms=document.querySelectorAll(
    '.device-native-browse-form, .project-action-dialog form, .project-access-choice, .device-confirm form'
  );
  for(const form of managedForms){
    form.addEventListener("submit",async event=>{
      const token=form.querySelector('input[name="csrf"]');
      if(!(token instanceof HTMLInputElement))return;
      // Always refresh: a second browser tab may have rotated the HttpOnly
      // CSRF cookie even while this form's timestamp still looks recent.
      event.preventDefault();
      if(form.dataset.refreshing==="yes")return;
      form.dataset.refreshing="yes";
      submitting=true;
      const submitter=event.submitter;
      const accessForm=form.classList.contains("project-access-choice");
      const busy=form.dataset.busy;
      let busyStatus=null;
      if(busy){
        busyStatus=document.createElement("output");
        busyStatus.className="form-status";
        busyStatus.textContent=busy;
        form.appendChild(busyStatus);
      }
      const buttons=Array.from(form.querySelectorAll('button[type="submit"]'));
      const buttonStates=buttons.map(button=>button.disabled);
      for(const button of buttons)button.disabled=true;
      try{
        const access=accessForm&&submitter instanceof HTMLButtonElement&&submitter.name==="access"
          ?submitter.value:null;
        if(accessForm&&!["off","readonly","write"].includes(access))
          throw new Error("Missing access choice");
        // GET is read-only and refreshes the session-bound nonce + CSRF
        // cookie; never reuse another project's token or submit on failure.
        const response=await fetch(window.location.pathname+"?csrf-refresh=1",{
          method:"GET",credentials:"same-origin",cache:"no-store"
        });
        if(!response.ok||!response.headers.get("content-type")?.includes("text/html"))
          throw new Error("Device session refresh failed");
        const updated=new DOMParser().parseFromString(await response.text(),"text/html");
        const action=form.getAttribute("action");
        const idField=form.querySelector('input[name="project_id"]')?
          "project_id":"device_id";
        const id=form.querySelector('input[name="'+idField+'"]')?.value;
        if(!id||!action)throw new Error("Missing form identity");
        const client=form.querySelector('input[name="client_id"]')?.value;
        const current=Array.from(updated.querySelectorAll('form[action="'+action+'"]'))
          .find(item=>item.querySelector('input[name="'+idField+'"]')?.value===id&&
            (!accessForm||item.querySelector('input[name="client_id"]')?.value===client));
        const fresh=current?.querySelector('input[name="csrf"]')?.value;
        if(!fresh||fresh.split(".")[0].length!==13)throw new Error("Fresh owner form unavailable");
        if(accessForm){
          // Revalidate the exact app and requested mode after refreshing.
          // A revoked or changed policy must not replay an old Edit choice.
          const choice=Array.from(current.querySelectorAll('button[name="access"]'))
            .find(button=>button.value===access&&!button.disabled);
          if(!client||!choice)throw new Error("Access choice changed");
          const selected=document.createElement("input");
          selected.type="hidden";selected.name="access";selected.value=access;
          form.appendChild(selected);
        }
        token.value=fresh;
        // The user already clicked the original, validated submit button;
        // submit once without invoking the refresh handler again.
        HTMLFormElement.prototype.submit.call(form);
      }catch{
        form.dataset.refreshing="no";
        submitting=false;
        busyStatus?.remove();
        for(const [index,button] of buttons.entries())button.disabled=buttonStates[index];
        let status=form.querySelector(".project-form-refresh-error");
        if(!status){
          status=document.createElement("p");
          status.className="project-form-refresh-error";
          status.setAttribute("role","alert");
          form.appendChild(status);
        }
        status.textContent="This did not work. Reload the page and try again.";
      }
    });
  }
})();
`;
