#![no_std]

use soroban_sdk::{
    contract, contracterror, contractimpl, contracttype, symbol_short, Address, BytesN, Env,
    Symbol,
};

const PERSISTENT_TTL_THRESHOLD: u32 = 100;
const PERSISTENT_TTL_EXTEND_TO: u32 = 100_000;

#[contracttype]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Registration {
    pub enabled: bool,
    pub label: Symbol,
    pub registered_at_ledger: u32,
}

#[contracttype]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Attestation {
    pub wasm_hash: BytesN<32>,
    pub observed_ledger: u32,
    pub submitted_at_ledger: u32,
    pub watcher: Address,
}

#[contracttype]
#[derive(Clone)]
pub enum DataKey {
    Admin,
    Watcher,
    Registration(Address),
    Attestation(Address),
}

#[contracterror]
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
#[repr(u32)]
pub enum ContractError {
    AlreadyInitialized = 1,
    NotInitialized = 2,
    NotFound = 3,
    TargetDisabled = 4,
    InvalidLedger = 5,
}

#[contract]
pub struct WatchtowerRegistry;

#[contractimpl]
impl WatchtowerRegistry {
    pub fn initialize(
        env: Env,
        admin: Address,
        watcher: Address,
    ) -> Result<(), ContractError> {
        if env.storage().instance().has(&DataKey::Admin) {
            return Err(ContractError::AlreadyInitialized);
        }

        admin.require_auth();

        env.storage().instance().set(&DataKey::Admin, &admin);
        env.storage().instance().set(&DataKey::Watcher, &watcher);

        Ok(())
    }

    pub fn register(
        env: Env,
        target: Address,
        label: Symbol,
    ) -> Result<(), ContractError> {
        let admin = Self::admin(&env)?;
        admin.require_auth();

        let registration = Registration {
            enabled: true,
            label: label.clone(),
            registered_at_ledger: env.ledger().sequence(),
        };

        let key = DataKey::Registration(target.clone());
        env.storage().persistent().set(&key, &registration);
        env.storage().persistent().extend_ttl(
            &key,
            PERSISTENT_TTL_THRESHOLD,
            PERSISTENT_TTL_EXTEND_TO,
        );

        env.events().publish(
            (Symbol::new(&env, "registered"), target),
            label,
        );

        Ok(())
    }

    pub fn unregister(
        env: Env,
        target: Address,
    ) -> Result<(), ContractError> {
        let admin = Self::admin(&env)?;
        admin.require_auth();

        let key = DataKey::Registration(target.clone());
        let mut registration: Registration = env
            .storage()
            .persistent()
            .get(&key)
            .ok_or(ContractError::NotFound)?;

        registration.enabled = false;

        env.storage().persistent().set(&key, &registration);
        env.storage().persistent().extend_ttl(
            &key,
            PERSISTENT_TTL_THRESHOLD,
            PERSISTENT_TTL_EXTEND_TO,
        );

        env.events().publish(
            (Symbol::new(&env, "unregistered"), target),
            (),
        );

        Ok(())
    }

    pub fn set_watcher(
        env: Env,
        new_watcher: Address,
    ) -> Result<(), ContractError> {
        let admin = Self::admin(&env)?;
        admin.require_auth();

        let old_watcher = Self::watcher(&env)?;

        env.storage()
            .instance()
            .set(&DataKey::Watcher, &new_watcher);

        env.events().publish(
            (
                Symbol::new(&env, "watcher_changed"),
                old_watcher,
            ),
            new_watcher,
        );

        Ok(())
    }

    pub fn attest(
        env: Env,
        target: Address,
        wasm_hash: BytesN<32>,
        observed_ledger: u32,
    ) -> Result<(), ContractError> {
        let watcher = Self::watcher(&env)?;
        watcher.require_auth();

        let registration_key = DataKey::Registration(target.clone());
        let registration: Registration = env
            .storage()
            .persistent()
            .get(&registration_key)
            .ok_or(ContractError::NotFound)?;

        if !registration.enabled {
            return Err(ContractError::TargetDisabled);
        }

        let attestation_key = DataKey::Attestation(target.clone());

        if let Some(previous) = env
            .storage()
            .persistent()
            .get::<DataKey, Attestation>(&attestation_key)
        {
            if observed_ledger < previous.observed_ledger {
                return Err(ContractError::InvalidLedger);
            }

            if wasm_hash == previous.wasm_hash {
                return Ok(());
            }
        }

        let attestation = Attestation {
            wasm_hash,
            observed_ledger,
            submitted_at_ledger: env.ledger().sequence(),
            watcher: watcher.clone(),
        };

        env.storage()
            .persistent()
            .set(&attestation_key, &attestation);
        env.storage().persistent().extend_ttl(
            &attestation_key,
            PERSISTENT_TTL_THRESHOLD,
            PERSISTENT_TTL_EXTEND_TO,
        );

        env.events().publish(
            (Symbol::new(&env, "attested"), target),
            attestation,
        );

        Ok(())
    }

    pub fn get_registration(
        env: Env,
        target: Address,
    ) -> Option<Registration> {
        env.storage()
            .persistent()
            .get(&DataKey::Registration(target))
    }

    pub fn get_attestation(
        env: Env,
        target: Address,
    ) -> Option<Attestation> {
        env.storage()
            .persistent()
            .get(&DataKey::Attestation(target))
    }

    pub fn get_admin(env: Env) -> Address {
        env.storage()
            .instance()
            .get(&DataKey::Admin)
            .unwrap()
    }

    pub fn get_watcher(env: Env) -> Address {
        env.storage()
            .instance()
            .get(&DataKey::Watcher)
            .unwrap()
    }

    fn admin(env: &Env) -> Result<Address, ContractError> {
        env.storage()
            .instance()
            .get(&DataKey::Admin)
            .ok_or(ContractError::NotInitialized)
    }

    fn watcher(env: &Env) -> Result<Address, ContractError> {
        env.storage()
            .instance()
            .get(&DataKey::Watcher)
            .ok_or(ContractError::NotInitialized)
    }
}

#[cfg(test)]
mod test {
    use super::*;
    use soroban_sdk::{
        testutils::{Address as _, Ledger},
        Address, BytesN, Env,
    };

    fn setup() -> (
        Env,
        WatchtowerRegistryClient<'static>,
        Address,
        Address,
        Address,
    ) {
        let env = Env::default();
        env.mock_all_auths();

        let contract_id = env.register(WatchtowerRegistry, ());
        let client = WatchtowerRegistryClient::new(&env, &contract_id);

        let admin = Address::generate(&env);
        let watcher = Address::generate(&env);
        let target = Address::generate(&env);

        client.initialize(&admin, &watcher);

        (env, client, admin, watcher, target)
    }

    #[test]
    fn initialize_register_attest_and_get() {
        let (env, client, _admin, watcher, target) = setup();

        let label = symbol_short!("target");
        let wasm_hash = BytesN::from_array(&env, &[1u8; 32]);

        client.register(&target, &label);
        client.attest(&target, &wasm_hash, &10);

        let registration = client.get_registration(&target).unwrap();
        assert!(registration.enabled);
        assert_eq!(registration.label, label);

        let attestation = client.get_attestation(&target).unwrap();
        assert_eq!(attestation.wasm_hash, wasm_hash);
        assert_eq!(attestation.observed_ledger, 10);
        assert_eq!(attestation.watcher, watcher);
    }

    #[test]
    fn attest_target_not_registered_fails() {
        let (_env, client, _admin, _watcher, target) = setup();
        let hash = BytesN::from_array(&_env, &[2u8; 32]);

        assert_eq!(
            client.try_attest(&target, &hash, &10).unwrap_err(),
            Ok(ContractError::NotFound)
        );
    }

    #[test]
    fn attest_with_backward_ledger_fails() {
        let (env, client, _admin, _watcher, target) = setup();

        client.register(&target, &symbol_short!("target"));

        let first_hash = BytesN::from_array(&env, &[3u8; 32]);
        let second_hash = BytesN::from_array(&env, &[4u8; 32]);

        client.attest(&target, &first_hash, &20);

        assert_eq!(
            client
                .try_attest(&target, &second_hash, &19)
                .unwrap_err(),
            Ok(ContractError::InvalidLedger)
        );
    }

    #[test]
    fn same_hash_is_idempotent_without_new_attestation() {
        let (env, client, _admin, _watcher, target) = setup();

        client.register(&target, &symbol_short!("target"));

        let hash = BytesN::from_array(&env, &[5u8; 32]);

        client.attest(&target, &hash, &20);
        let first = client.get_attestation(&target).unwrap();

        client.attest(&target, &hash, &25);
        let second = client.get_attestation(&target).unwrap();

        assert_eq!(first, second);
    }

    #[test]
    fn unregister_then_attest_fails() {
        let (env, client, _admin, _watcher, target) = setup();

        client.register(&target, &symbol_short!("target"));
        client.unregister(&target);

        let hash = BytesN::from_array(&env, &[6u8; 32]);

        assert_eq!(
            client.try_attest(&target, &hash, &10).unwrap_err(),
            Ok(ContractError::TargetDisabled)
        );
    }
}
