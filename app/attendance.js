"use strict";
document.querySelectorAll("[data-geo]").forEach(button => {
  button.addEventListener("click", () => {
    const form=button.closest("form"), target=button.dataset.geo, status=form.querySelector("[data-geo-status]");
    if(!window.isSecureContext || !navigator.geolocation){status.textContent="此浏览器环境不支持定位。手机需受信任 HTTPS；可联系教师人工核验。";return;}
    button.disabled=true; status.textContent="请求浏览器定位权限…";
    navigator.geolocation.getCurrentPosition(p=>{
      if(target==="teacher"){form.elements.latitude.value=p.coords.latitude.toFixed(7);form.elements.longitude.value=p.coords.longitude.toFixed(7);}
      else {form.elements.lat.value=p.coords.latitude;form.elements.lon.value=p.coords.longitude;form.elements.accuracy.value=p.coords.accuracy;}
      status.textContent="定位完成，设备报告精度约 "+Math.round(p.coords.accuracy)+" 米。"+(target==="student"?" 提交后由服务器计算围栏距离。":" 请确认这是实际教室位置。");
      button.disabled=false;
    },err=>{
      status.textContent="定位失败："+(err.code===1?"权限未授予":err.code===2?"位置不可用":"请求超时")+"。请重试或联系教师。";button.disabled=false;
    },{enableHighAccuracy:true,maximumAge:0,timeout:15000});
  });
});
document.querySelectorAll("[data-photo]").forEach(panel=>{
 const input=panel.querySelector("input[type=file]"), video=panel.querySelector("video"), preview=panel.querySelector("img"), status=panel.querySelector("[data-photo-status]");
 const open=panel.querySelector("[data-camera-start]"), shot=panel.querySelector("[data-camera-shot]"), stop=panel.querySelector("[data-camera-stop]");
 let stream=null, lastUrl=null;
 function close(){if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;video.hidden=true;shot.disabled=true;stop.disabled=true;}
 function show(file){if(lastUrl)URL.revokeObjectURL(lastUrl);lastUrl=URL.createObjectURL(file);preview.src=lastUrl;preview.hidden=false;status.textContent="照片已选中。提交后才上传到本地课堂服务器。";}
 async function normalize(file){try {
   const bitmap=await createImageBitmap(file);const ratio=Math.min(1,1600/Math.max(bitmap.width,bitmap.height));const canvas=document.createElement("canvas");
   canvas.width=Math.max(1,Math.round(bitmap.width*ratio));canvas.height=Math.max(1,Math.round(bitmap.height*ratio));
   canvas.getContext("2d").drawImage(bitmap,0,0,canvas.width,canvas.height);bitmap.close();
   const blob=await new Promise(r=>canvas.toBlob(r,"image/jpeg",0.82));if(!blob)throw Error("encoding");
   const data=new DataTransfer();data.items.add(new File([blob],"classroom.jpg",{type:"image/jpeg"}));input.files=data.files;show(input.files[0]);
 } catch(e){show(file);status.textContent="已选原始文件，大小须≤3 MB、格式须JPEG/PNG；原图可能含元数据。";}}
 input.addEventListener("change",()=>{if(input.files.length)normalize(input.files[0]);});
 open.addEventListener("click",async()=>{if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia){status.textContent="相机实时预览需要安全环境。可改用下方拍照/选择文件。";return;}
    close();try{stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:"environment"}},audio:false});video.srcObject=stream;video.hidden=false;await video.play();shot.disabled=false;stop.disabled=false;status.textContent="相机已开启，可拍摄课堂环境，避免拍入无关人员。";}catch(e){close();status.textContent="相机不可用，可以使用拍照/选择文件。";}
 });
 shot.addEventListener("click",()=>{if(!stream||!video.videoWidth)return;const c=document.createElement("canvas");const scale=Math.min(1,1600/Math.max(video.videoWidth,video.videoHeight));c.width=Math.round(video.videoWidth*scale);c.height=Math.round(video.videoHeight*scale);c.getContext("2d").drawImage(video,0,0,c.width,c.height);c.toBlob(async b=>{if(!b)return;const dt=new DataTransfer();dt.items.add(new File([b],"classroom.jpg",{type:"image/jpeg"}));input.files=dt.files;show(input.files[0]);close();},"image/jpeg",.82);});
 stop.addEventListener("click",close);window.addEventListener("pagehide",close);
});
document.querySelectorAll("select[name=mode]").forEach(s=>{const block=s.closest("form").querySelector("[data-policy-geo]");if(!block)return;function update(){block.hidden=!["geo","both"].includes(s.value);}s.addEventListener("change",update);update();});
