{
  swaylock-effects,
  pam,
  lib,
  python3,
}:
swaylock-effects.overrideAttrs (old: {
  pname = "swaylock-effects-security-key";
  patches = (old.patches or [ ]) ++ [
    ./parallel-key-auth.patch
    ./wallpaper-slide.patch
    ./indicator-drift.patch
    ./indicator-fit.patch
  ];
  postPatch = (old.postPatch or "") + ''
    cp ${./key-auth-client.c} key-auth-client.c
    cp ${./key-auth-client.h} key-auth-client.h
    cp ${./wallpaper-slide.c} wallpaper-slide.c
    cp ${./wallpaper-slide.h} wallpaper-slide.h
    cp ${./lock-status.c} lock-status.c
    cp ${./lock-status.h} lock-status.h
    cp ${./indicator-drift.c} indicator-drift.c
    cp ${./indicator-drift.h} indicator-drift.h
    substituteInPlace key-auth-client.c \
      --replace-fail '@keyAuthHelper@' "$out/libexec/swaylock-key-auth"
  '';
  postBuild = (old.postBuild or "") + ''
    $CC -std=c11 -Wall -Wextra -Werror -O2 \
      -I${lib.getDev pam}/include ${./key-auth-worker.c} \
      -L${lib.getLib pam}/lib -lpam -o swaylock-key-auth
  '';
  doCheck = true;
  checkPhase = ''
    runHook preCheck
    ${python3}/bin/python3 ${./worker.test.py} ${./key-auth-worker.c} ${lib.getDev pam}/include "$CC"
    ${python3}/bin/python3 ${./client.test.py} ${./key-auth-client.c} ${./key-auth-client.h} "$CC"
    ${python3}/bin/python3 ${./loop.test.py} ${old.src}/loop.c ${old.src}/log.c ${old.src}/include "$CC"
    ${python3}/bin/python3 ${./lock-status.test.py} ../lock-status.c "$CC"
    ${python3}/bin/python3 ${./indicator-drift.test.py} ../indicator-drift.h "$CC"
    runHook postCheck
  '';
  postInstall = (old.postInstall or "") + ''
    install -Dm755 swaylock-key-auth "$out/libexec/swaylock-key-auth"
  '';
})
