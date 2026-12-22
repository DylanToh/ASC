const field = document.getElementById("id_token");

if (field && window.location.hash) {

    // Transfer the recovery token into the form
    field.value = window.location.hash.slice(1);

    // Remove the token from the displayed address
    history.replaceState(
        null,
        "",
        window.location.pathname
    );

}