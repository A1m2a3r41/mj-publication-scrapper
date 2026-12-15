# mj_search_selenium.py – workflow

Renders in VS Code's Markdown preview (with a Mermaid extension) and on GitHub.

```mermaid
flowchart TD
    A([Start: python mj_search_selenium.py]) --> B[parse_args<br/>create output folder]
    B --> C{--profile given?}
    C -- no --> F
    C -- yes --> D{browser = firefox?}
    D -- no --> X2[/"Print error<br/>exit 2"/]
    D -- yes --> E[find_firefox_profile<br/>copy_profile to temp folder]
    E -- fails --> X2
    E -- ok --> F[make_driver<br/>Chrome / Edge / Firefox]
    F -- launch fails --> X3[/"Print hint, clean up profile<br/>exit 2"/]
    F -- ok --> G[driver.get Pesquisa.aspx]

    G --> H{--keep-portuguese?}
    H -- no --> I[switch_to_english<br/>click 'English Version']
    H -- yes --> J
    I --> J[fill_form<br/>district → NIPC / entity → dates → publication type]

    J --> K[/"Print instructions<br/>user solves reCAPTCHA in the browser"/]
    K --> L

    subgraph WAIT [wait_for_results – polls every 0.5 s]
        L{Results grid<br/>present?}
        L -- no --> M{Captcha token<br/>set and auto-search<br/>not yet clicked?}
        M -- yes --> N[Click 'Pesquisar' once]
        M -- no --> O{Timeout<br/>reached?}
        N --> O
        O -- no --> L
    end

    L -- yes --> P
    O -- yes --> X4[/"No grid appeared<br/>exit 1"/]

    subgraph SCRAPE [scrape_all_pages]
        P[read_rows on current page] --> Q{First page<br/>and 0 rows?}
        Q -- yes --> R[Save debug_grid.html<br/>and debug_results.png]
        Q -- no --> S
        R --> S[Append rows to all_rows]
        S --> T{go_next_page:<br/>'Next' link exists<br/>and grid advanced?}
        T -- yes, up to MAX_PAGES --> P
    end

    T -- no --> U[driver.quit<br/>delete temp profile]
    U --> V[build_records<br/>de-duplicate, English headers]
    V --> W{--translate?}
    W -- yes --> W1[maybe_translate<br/>Act/Fact → Act/Fact EN]
    W -- no --> Y
    W1 --> Y[write_outputs<br/>CSV + JSON]
    Y --> Z([Done, exit 0])

    WAIT -. window closed .-> CL[NoSuchWindowException]
    SCRAPE -. window closed .-> CL
    CL --> CK{Any rows<br/>collected?}
    CK -- no --> X5[/"exit 1"/]
    CK -- yes --> U
```

## Notes

- **Manual step:** the only step the script waits on is you solving the reCAPTCHA. It never interacts with the challenge; it only reads whether the page reports a solved token, then clicks "Pesquisar" (or waits for you to, with `--manual-search`).
- **Cleanup:** the `finally` block always quits the browser and deletes the temporary Firefox profile copy, whichever exit path is taken.
- **Partial results:** `all_rows` is owned by `main()`, so if the window is closed mid-scrape, pages already read are still written out.
