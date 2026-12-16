FROM busybox:1.36
# only the site itself: not this file, alf.toml or .dockerignore
COPY index.html styles.css main.js /site/
COPY assets /site/assets
COPY shots /site/shots
LABEL smartalfred.static=/site
