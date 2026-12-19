# Ory services, Keto and Oathkeeper

ManagementPortal can let [Ory Keto](https://www.ory.sh/keto/) decide who may do what, with
[Ory Oathkeeper](https://www.ory.sh/oathkeeper/) checking requests before they reach the services. Both are off by
default: `radar_keto` and `radar_oathkeeper` are not installed, and ManagementPortal decides from its own tokens
(`management_portal.authorization.backend: token`).

- If you do not install Kratos, Hydra or the self-enrolment UI, and do not want Keto, this version needs no action.
- If you run Kratos, Hydra or the self-enrolment UI, follow [Upgrade an existing installation](#upgrade-an-existing-installation).
- To start using Keto and Oathkeeper, follow [Install Keto and Oathkeeper](#install-keto-and-oathkeeper) after that.

## Secrets

All of these are set in `etc/secrets.yaml`. On a new installation `bin/generate-secrets` creates every one except
`id_token_jwks`. On an existing installation add them by hand: `bin/generate-secrets` would replace all your passwords.

| Value | Needed for |
|-------|------------|
| `radar_kratos.secrets.webhook_api_key` | Kratos. At least 32 characters. Also given to ManagementPortal. |
| `radar_self_enrolment_ui.config.secrets.internalApiKey` | The self-enrolment UI. The chart generates one if you leave it out. |
| `radar_hydra.oauth_clients.delegate-api.client_secret` | Hydra, only if you enable the `delegate-api` client. |
| `radar_hydra.oauth_clients.platform_backend.client_secret` | Hydra, only if you enable the `platform_backend` client. The platform-backend services use the same value. |
| `radar_self_enrolment_ui.config.secrets.tokenHookApiKey` | Only for the [token hook](#hydras-token-hook). The chart generates one if you leave it out, but then Hydra cannot be given the same value. |
| `radar_oathkeeper.secrets.id_token_jwks` | Oathkeeper. The private key that signs its ID tokens. |

Add the first four (the ones you need):

```shell
key="$(openssl rand -hex 32)" yq -i '.radar_kratos.secrets.webhook_api_key = strenv(key)' etc/secrets.yaml
key="$(openssl rand -hex 32)" yq -i '.radar_self_enrolment_ui.config.secrets.internalApiKey = strenv(key)' etc/secrets.yaml
key="$(openssl rand -hex 32)" yq -i '.radar_hydra.oauth_clients.delegate-api.client_secret = strenv(key)' etc/secrets.yaml
key="$(openssl rand -hex 32)" yq -i '.radar_hydra.oauth_clients.platform_backend.client_secret = strenv(key)' etc/secrets.yaml
```

Create the Oathkeeper key, on new installations too:

```shell
jwks="$(docker run --rm oryd/oathkeeper:v26.2.0 credentials generate --alg RS256)" yq -i '.radar_oathkeeper.secrets.id_token_jwks = strenv(jwks)' etc/secrets.yaml
```

The `ory-secrets` release turns `webhook_api_key` and `id_token_jwks` into the Kubernetes Secrets
`radar-kratos-webhook-key` and `radar-oathkeeper-id-token`. Do not create those two yourself, or Helm refuses to
install the release. After changing a value, run `helmfile sync` and then restart the pods that read it: ManagementPortal
and Kratos together for the webhook key, Oathkeeper for the signing key.

**Set a `client_secret` for every client you enable under `radar_hydra.oauth_clients`.** The radar-hydra chart 0.4.0 refuses
to render when an enabled client has none, unless its `tokenEndpointAuthMethod` is `none`. `ManagementPortalapp` is enabled
by default and needs the same value as `management_portal.managementportal.frontend_client_secret`. Helmfile fills it in
from there, so you only set it if you want a different value in `radar_hydra`. Then keep both equal, or the
ManagementPortal login breaks.

## Upgrade an existing installation

### What changed

- **Kratos** does not start without `webhook_api_key`. The Ingress for its admin API is now off, because that API has no
  login; keep it off. Registration is no longer reachable through the public Kratos address, only through the
  self-enrolment UI.
- **Hydra** now uses `radar_hydra.secrets`. Earlier versions ignored those values and generated new ones on each upgrade.
- **ManagementPortal** does not install with `identity_server.internal: false` unless it has a webhook key. It gets the
  key automatically when `radar_kratos` is installed. If your Kratos runs elsewhere, set
  `identity_server.webhook_api_key.existingSecret`.
- **The self-enrolment UI** is now two Deployments, with new images. Settings for the login and enrolment pages moved to
  `authApp`. It uses `server_name` instead of `serverName`, `kratosPublicUrl` and `kratosBrowserUrl`. Its Ingress turns on
  regular expressions in nginx, which then apply to every Ingress path on the same host: check your own custom paths.
- **Hydra** (radar-hydra 0.4.0) fails to render when an enabled client has no `client_secret`; the old default `secret`
  is gone (see [Secrets](#secrets)). `delegate-api` tokens now have the audience `platform-backend`. There is a new client
  `platform_backend`, off by default, for the platform-backend services.
- **ManagementPortal** (chart 1.8.0) refuses an image older than 3.1.0 when `identity_server.internal=false` or the
  authorization backend is `shadow` or `keto`. The chart's appVersion is still 3.0.0, so until the ManagementPortal release
  is out, set `management_portal.image.tag` to a 3.1.0 build.
- **ManagementPortal permissions**, also with Keto off: a project administrator can no longer create, change or delete
  organization-level users, or grant organization roles such as `ORGANIZATION_ADMIN`. That needs an organization
  administrator or a system administrator. Reading is unchanged. 403 messages no longer name the user or the entity.
- **The self-enrolment UI** (0.5.0): without `platformBackendUrl`, enrolment is closed. Set `platformBackendUrl`, or set
  `allowEnrolmentWithoutStatus: true` to keep every study open.
- **Signed consent** is no longer read from the part of the Kratos identity that participants can edit. Existing consent
  has to be copied once, otherwise the self-enrolment UI shows those participants as having none.

### Steps

1. Back up the Kratos, Hydra and ManagementPortal databases.

2. Add the [secrets](#secrets).

3. If you run Hydra, keep the secrets it uses now. Without this step it cannot read its signing keys after the upgrade.

   ```shell
   key="$(kubectl get secret radar-hydra -o jsonpath='{.data.secretsSystem}' | base64 -d)" yq -i '.radar_hydra.secrets.system = strenv(key)' etc/secrets.yaml
   key="$(kubectl get secret radar-hydra -o jsonpath='{.data.secretsCookie}' | base64 -d)" yq -i '.radar_hydra.secrets.cookie = strenv(key)' etc/secrets.yaml
   ```

4. If you use Kratos, save the list of staff accounts that are linked to a Kratos identity, for the check in step 7.
   The upgrade removes every link that two or more accounts share, so make this list first. Run this on the
   `managementportal` database:

   ```sql
   SELECT DISTINCT u.login, u.email, u.identity, r.authority_name
   FROM radar_user u
   JOIN role_users ru ON ru.users_id = u.id
   JOIN radar_role r ON r.id = ru.roles_id
   WHERE u.identity IS NOT NULL
     AND r.authority_name NOT IN ('ROLE_PARTICIPANT', 'ROLE_INACTIVE_PARTICIPANT')
   ORDER BY u.login;
   ```

5. If you use the self-enrolment UI, copy the signed consent:

   1. Stop the UI, so that nobody enrols while the script runs.

      ```shell
      kubectl scale deployment radar-self-enrolment-ui --replicas=0
      ```

   2. Open a connection to the Kratos admin API and leave it running.

      ```shell
      kubectl port-forward service/radar-kratos-admin 4434:80
      ```

   3. In another terminal, see what would be copied. This writes nothing.

      ```shell
      bin/migrate-consent
      ```

   4. Copy it. Run the script again afterwards: `to_copy` and `failed` should both be 0.

      ```shell
      bin/migrate-consent --apply
      ```

   The script needs Python 3. It never changes consent that has already been copied, and it leaves the original in place.
   `different` counts participants whose two copies are not the same; compare those by hand. Participants could edit the
   original, so the copy is only as reliable as the original. Do not copy again once the new version is in use, because
   later edits would then be taken for signed consent.

6. Upgrade.

   ```shell
   helmfile sync
   ```

7. Check the staff accounts from step 4. Earlier versions could link a staff account to an identity that belongs to
   someone else, and whoever owns the identity can sign in as that account. Open the connection to the Kratos admin API
   again, because the upgrade closed the one from step 5:

   ```shell
   kubectl port-forward service/radar-kratos-admin 4434:80
   ```

   For each account, compare the email address with that of the identity:

   ```shell
   curl -s http://localhost:4434/admin/identities/<identity> | jq -r .traits.email
   ```

   If they differ, or the identity does not exist, remove the link. The person then has to register again to get a new
   one. Accounts in the list that no longer have an identity after the upgrade shared it with another account, and need
   the same.

   ```sql
   UPDATE radar_user SET identity = NULL WHERE login = '<login>';
   ```

   Participants who shared an identity lose their link too. The backup from step 1 shows which ones.

## Hydra's token hook

Hydra can ask the self-enrolment UI to refresh the claims in each token it issues. Without it, refreshed tokens keep the
old claims. No chart sets it up. The radar-hydra chart has no value for it, but it passes `hydra.hydra.config` on to
Hydra, so you can set the Hydra keys yourself in `etc/production.yaml`. The URL is the UI's auth app,
path `/api/token-hook`; Hydra sends the key in the `Authorization` header and the auth app checks it against `tokenHookApiKey`. Use the same value in both places, set in `etc/secrets.yaml`:

```yaml
radar_self_enrolment_ui:
  config:
    secrets:
      tokenHookApiKey: <key>
radar_hydra:
  hydra:
    hydra:
      config:
        oauth2:
          token_hook:
            url: http://radar-self-enrolment-ui-auth/api/token-hook
            auth:
              type: api_key
              config:
                in: header
                name: Authorization
                value: Bearer <key>
```

The key then also sits in Hydra's configuration. The chart's network policy admits Hydra to the auth app, not to the portal,
so do not use the portal's address here. While the hook cannot be reached, Hydra refuses to issue tokens.

## Install Keto and Oathkeeper

1. Create the Oathkeeper signing key, see [Secrets](#secrets).

2. In `etc/production.yaml`, set `_install: true` for `radar_hydra`, `radar_keto` and `radar_oathkeeper`.

3. Create the `keto` database. A new installation does this for you, so skip this step there.

   With `cloudnative_postgresql`, first add the user and its Secret:

   ```shell
   helmfile sync -l name=radar-cloudnative-postgresql
   ```

   Then create the database:

   ```shell
   kubectl exec -i "$(kubectl get pod -o name -l cnpg.io/cluster=radar-cloudnative-postgresql-cluster,cnpg.io/instanceRole=primary)" -c postgres -- psql -c 'CREATE DATABASE keto OWNER keto'
   ```

   If it says that the role `keto` does not exist, wait a minute for the operator to create it and try again.

   If you set `secret.users`, `postInitSQL` or `roles` under `cloudnative_postgresql` yourself, your lists replace the ones
   in `etc/radar-keto/cloudnative-postgresql.yaml`. Add the `keto` entries from that file to yours first.

   With the older `postgresql` chart or an external database, create the database, the user and the Secret
   `radar-cloudnative-postgresql-keto` by hand, see
   [external databases](external_postgresql_databases.md#kratos-and-hydra-configuration).

4. Install. The order is: database, Hydra and Keto, then Oathkeeper, which is not ready until it has Hydra's public keys.

   ```shell
   helmfile sync
   ```

5. Let ManagementPortal send its data to Keto while it still decides by itself. In `etc/production.yaml`:

   ```yaml
   management_portal:
     authorization:
       backend: shadow
       keto:
         readUrl: http://radar-keto-read:4466
         writeUrl: http://radar-keto-write:4467
   ```

   Run `helmfile sync` again.

   If you run services built on radar-jersey (see [radar-jersey services](#radar-jersey-services)), set them to `shadow` now too.

6. Send the existing users, roles and projects to Keto. Changes made before `writeUrl` was set are not sent on their own:
   start a full sync with the access token of a system administrator, or wait for the one that runs every night.

   ```shell
   curl -X POST -H "Authorization: Bearer $TOKEN" https://<server_name>/managementportal/api/admin/keto/resync
   ```

   Do not go on to step 7 while `failed` in the answer is above 0. Fix the cause shown in the ManagementPortal logs and
   run it again.

7. Watch the ManagementPortal logs for `authz_shadow_mismatch` (Keto disagrees) and `authz_shadow_error` (Keto cannot be
   reached). When there are none left, set `backend: keto`. Setting it back to `token` undoes this.

8. Optional: send outside traffic through Oathkeeper. First check that it passes requests on. This must print `200`:

   ```shell
   kubectl port-forward service/radar-oathkeeper-proxy 4455:4455
   ```

   ```shell
   curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $TOKEN" http://localhost:4455/managementportal/api/projects
   ```

   Then switch, at a quiet time: two Ingresses cannot serve the same path, so the old ones go off as the new one comes on.

   ```yaml
   management_portal:
     ingress:
       enabled: false
   radar_kratos:
     kratos:
       ingress:
         public:
           enabled: false
   radar_oathkeeper:
     oathkeeper:
       ingress:
         proxy:
           enabled: true
   ```

   Other paths it takes over are listed under `oathkeeper.ingress.proxy.hosts` in the chart. Turn off any Ingress of your
   own on those paths as well. Run `helmfile sync`, then check that you can sign in. To go back, remove these settings and
   run `helmfile sync` again.

## platform-backend settings

There is no Helm chart for the platform-backend services, so set these in each service's `config.yaml`. Use the chart
service names:

- `gateway.jwksUrl`, `gateway.issuer`, `gateway.audience`: Oathkeeper's `radar-oathkeeper-api` (port 4456) and `radar-oathkeeper-proxy`.
- `keto.readUrl`: `http://radar-keto-read:4466`.
- Hydra: `radar-hydra-public`. Kratos admin: `radar-kratos-admin`, path `/admin/identities`.
- Client secrets: `delegate-api` uses the `delegate-api` client and user-service, project-service and data-sources-service
  use `platform_backend`. Enable both in `radar_hydra.oauth_clients` and set their secrets. user-service has no default
  secret any more and does not start without one.
- Oathkeeper only accepts tokens with the audience `platform-backend`. `delegate-api` has it. Add it to any other client
  that calls these services.
- Their pods need the labels named in the `radar-keto` and `radar-oathkeeper` chart READMEs, or the network policies block them.

### Services that provision organizations, projects and accounts

project-service and user-service have routes to create organizations, projects and accounts, and to look them up by name,
identity or exact email. Only client-credentials callers listed in the service's own config may use them:

1. In `radar_oathkeeper`, add `file:///etc/rules/platform-backend-provisioning.yaml` to
   `oathkeeper.oathkeeper.config.access_rules.repositories` (see `etc/base.yaml`; repeat the three other files, because
   a list replaces the default). The chart mounts the file already.
2. List the caller's Hydra client id in project-service `gateway.clients` and in user-service `serviceClients`
   (`USER_SERVICE_SERVICE_CLIENTS`, comma-separated). Both default to `delegate-api`, so keep it in the list.
3. Give that client the `client_credentials` grant and the audience `platform-backend` in `radar_hydra.oauth_clients`.

## Second factor (authenticator app)

The self-enrolment UI can ask for an authenticator app code at sign-in, and an OAuth client can require it with
`acr_values=aal2`. Kratos has the `totp` method on already, and nobody is asked for a code until they set one up in
account settings. To let the UI read a session that has passed only the password step, set
`radar_kratos.kratos.config.session.whoami.required_aal: aal1` (see `etc/base.yaml`) and run `helmfile sync`. Hydra's
`urls.logout` already points at the UI's logout page, so sign-out needs no new setting. Tokens get an `aal` claim from
the token hook, so turn the hook on ([Hydra's token hook](#hydras-token-hook)) if refreshed tokens must keep it.

## radar-jersey services

Services built with the new radar-jersey release read two settings: `AUTH_AUTHORIZATION_BACKEND` (`token`, `shadow` or
`keto`; default `token`; any other value stops start-up) and `AUTH_KETO_READ_URL`, which `shadow` and `keto` require, for
example `http://radar-keto-read:4466`. Older images ignore both.

The radar-keto network policy admits these services on port 4466 by default. When network policies are enforced, the
service also needs an egress rule to Keto, which these chart versions or newer have: app-config 1.7.4, radar-appserver
0.10.5, radar-appserver-jersey 0.1.2, radar-gateway 1.9.3, radar-push-endpoint 0.7.3, radar-rest-sources-backend 1.6.3,
radar-upload-connect-backend 0.9.2. RADAR-Kubernetes pins older versions of some of them (for example radar_gateway
1.8.2) and does not change them, because newer versions contain other changes. Raise the `_chart_version` of a service
before you turn Keto on in it.
