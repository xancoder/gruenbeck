"""
Collect the water consumption of a Grünbeck soft water system and store it as CSV.

Modules: config (configuration file), device (web server of the soft water system),
storage (yearly data files), collector (the run of the data collector), mail (data and
error mails), report, report_sections, report_text and report_html (statistics of the data
mail), analysis (monthly statistics), cli (the commands gruenbeck-collect and
gruenbeck-analyse), preview (the command gruenbeck-preview-mail), rollover (the command
gruenbeck-log-rollover), errors (common base class of the expected errors) and version (the
version of the installed package).
"""
