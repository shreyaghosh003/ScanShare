"""Optional end-to-end browser test against a fresh ScanShare demo server."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
URL=os.getenv("TEST_URL","http://127.0.0.1:8765")
MODE=os.getenv("TEST_MODE","relay")
PAYLOAD=b"Hello from ScanShare!\n"
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"),args=["--no-sandbox"])
    receiver=browser.new_page(viewport={"width":1360,"height":900},accept_downloads=True)
    mobile=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
    errors=[]
    for page in (receiver,mobile): page.on("pageerror",lambda e:errors.append(str(e)))
    receiver.goto(URL); receiver.get_by_role("button",name="Receive files").click()
    receiver.locator("#roomName").fill("Laptop")
    receiver.get_by_role("button",name="Create QR code").click()
    expect(receiver.locator("#qr")).to_have_attribute("src",__import__("re").compile("^blob:"))
    if MODE=="direct":
        receiver.get_by_role("button",name="Settings").click()
        expect(receiver.locator("#directToggle")).to_be_enabled()
        receiver.locator("#directToggle").check()
    link=receiver.locator("#roomLink").inner_text()
    mobile.goto(link)
    expect(mobile.locator("#sendTitle")).to_have_text("Send to Laptop")
    mobile.locator("#senderName").fill("Phone")
    mobile.locator("#fileInput").set_input_files({"name":"sample.txt","mimeType":"text/plain","buffer":PAYLOAD})
    mobile.get_by_role("button",name="Request transfer").click()
    expect(receiver.locator("#incoming")).to_contain_text("Phone",timeout=15000)
    receiver.get_by_role("button",name="Accept",exact=True).click()
    expect(mobile.locator("#sendBadge")).to_have_text("Completed",timeout=60000)
    expect(receiver.locator("#history")).to_contain_text("Completed")
    expect(receiver.locator("#history")).to_contain_text("Direct ·" if MODE=="direct" else "Relay ·")
    receiver.get_by_role("button",name="Preview",exact=True).click()
    expect(receiver.locator("#previewContent")).to_contain_text("Hello from ScanShare!")
    receiver.locator("#previewDialog").get_by_role("button",name="Close",exact=True).click()
    with receiver.expect_download() as dl:
        receiver.get_by_role("button",name="Save",exact=True).click()
    assert Path(dl.value.path()).read_bytes()==PAYLOAD
    assert not errors,errors
    print("Browser "+MODE+" transfer passed (mobile viewport, approval, preview and byte-identical download).")
    browser.close()
