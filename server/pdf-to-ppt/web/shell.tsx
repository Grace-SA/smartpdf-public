import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { ToolNavigation } from "../../../src/ToolNavigation";
import { LeaveTaskDialog } from "../../../src/LeaveTaskDialog";
import { toolPaths } from "../../../src/published-routes";
import "../../../src/style.css";
import "../../../src/product.css";
import "../../../src/interaction.css";
import "../../../src/word/word.css";
import "./style.css";

function Header() {
  const [destination, setDestination] = useState("");
  function navigate(target: string) {
    if (document.body.dataset.hasFile) setDestination(target);
    else window.location.assign(target);
  }
  useEffect(() => {
    function guard(event: MouseEvent) {
      const link =
        event.target instanceof Element
          ? event.target.closest("a[href]")
          : null;
      if (
        !(link instanceof HTMLAnchorElement) ||
        !document.body.dataset.hasFile ||
        link.origin !== location.origin ||
        link.hasAttribute("download") ||
        link.closest(".tool-navigation") ||
        event.button !== 0 ||
        event.ctrlKey ||
        event.metaKey ||
        event.shiftKey ||
        event.altKey
      )
        return;
      event.preventDefault();
      setDestination(link.href);
    }
    document.addEventListener("click", guard);
    return () => document.removeEventListener("click", guard);
  }, []);
  return (
    <>
      <a className="brand" href="/" aria-label="Smart PDF home">
        <span className="brand-mark">S</span>
        <span className="brand-wordmark">
          Smart<strong>PDF</strong>
        </span>
      </a>
      <ToolNavigation
        active="pdfPpt"
        keepCurrent
        disabled={false}
        choose={(id) => navigate(toolPaths[id])}
      />
      {destination && (
        <LeaveTaskDialog
          description="Leaving requests deletion of temporary conversion files."
          keep={() => setDestination("")}
          leave={() => window.location.assign(destination)}
        />
      )}
    </>
  );
}
createRoot(document.getElementById("ppt-header")!).render(<Header />);
