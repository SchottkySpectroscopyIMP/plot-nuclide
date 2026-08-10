# plot-nuclide

The beta version of the program was developed by ZHANG Cheng (intern), a junior majoring in Applied Physics at South China University of Technology, July, 2026.

## Requirement

- `Python 3`
- [Inkscape](https://inkscape.org/) or [chromium](https://playwright.dev/python/docs/chrome-extensions).

## Usages

- `nubase-files`: storage nubase tables from [amdc](https://amdc.impcas.ac.cn/web/nubase_en.html). used for drawing the Nuclide Chart.
- `without-isomer`: generate a Nuclide Chart with only the G.S. nuclides.

```powershell
> cd without-isomer
> python draw_nuclide_chart.py "../nubase-files/nubase_4.mas20.txt" ` 
		--output nubase2020_chart.svg `
		--csv clean_display_data.csv `
		--stats chart_stats.json
```

- `with-isomer`: generate a Nuclide Chart containing no more than one isomeric state, if such a state exists for the nuclide.

```powershell
> cd with-isomer
> python draw_nuclide_chart.py "../nubase-files/nubase_4.mas20.txt" ` 
		--output nubase2020_chart.svg `
		--csv clean_display_data.csv `
		--stats chart_stats.json
```
